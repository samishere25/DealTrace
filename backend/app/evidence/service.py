"""Evidence packs: one ZIP per export with evidence.pdf, manifest.json and SHA256SUMS.

The PDF holds the deal summary, findings with the law quoted and the rule version that fired, the reviewers' decisions
(who, when, the note and who an escalation went to), the pre-sign warnings and overrides (from the audit log), the event timeline, and the hash chain with a Merkle inclusion proof. The manifest
records every file's SHA-256, the chain head and the proof, so the pack can be checked without DealTrace. The ZIP is
stored in the evidence bucket (object lock) with a retain-until date, and EVIDENCE_PACK_EXPORTED goes in the audit chain.

Verification reads the ZIP back from storage and checks: the stored object's SHA-256, its retention, every file
against SHA256SUMS and the manifest, the deal's event chain up to the exported head, and the Merkle proof.
"""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import service as audit
from app.audit.models import AuditLog
from app.auth.models import User
from app.core import clock, storage
from app.core.config import get_settings
from app.core.db import new_id
from app.core.errors import NotFound, ValidationFailed
from app.events.checkpoints import ALGORITHM, deal_inclusion, root_from_proof
from app.events.integrity import verify_events
from app.events.models import Deal, DealCurrent, DealEvent, DealVersion
from app.evidence.models import EvidencePack
from app.review.models import Finding, FindingReview
from app.review.views import shown_reviews
from app.rules import card_schema as cs
from app.rules.models import RuleVersion
from app.tenancy.models import Dealer

FORMAT = "dealtrace-evidence-pack-v1"
PDF, MANIFEST, SUMS = "evidence.pdf", "manifest.json", "SHA256SUMS"
ZIP_TIME = (2026, 1, 1, 0, 0, 0)  # fixed entry times, so the same files always give the same ZIP bytes
PRECHECK_ACTIONS = ("PRECHECK_RUN", "PRECHECK_RESOLVED", "PRECHECK_OVERRIDDEN")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def add_years(at: datetime, years: int) -> datetime:
    try:
        return at.replace(year=at.year + years)
    except ValueError:  # 29 February
        return at.replace(year=at.year + years, day=28)


# --- what goes in the pack -------------------------------------------------------------------------------------------


@dataclass
class PackData:
    deal_number: str
    dealer: str
    customer_initials: str
    status: str
    vehicle: str
    versions: list[dict[str, Any]]
    findings: list[dict[str, Any]]
    prechecks: list[dict[str, Any]]
    events: list[dict[str, Any]]
    chain: dict[str, Any]
    merkle: dict[str, Any] | None
    rule_versions: list[str] = field(default_factory=list)
    decisions: list[dict[str, Any]] = field(default_factory=list)


def _money(v: Any) -> str | None:
    return None if v is None else str(Decimal(str(v)).quantize(Decimal("0.01")))


def _names(session: Session, ids: set[str]) -> dict[str, str]:
    uuids = []
    for i in ids:
        try:
            uuids.append(UUID(i))
        except ValueError:
            continue
    rows = (
        session.execute(select(User.id, User.display_name).where(User.id.in_(uuids))).all() if uuids else []
    )
    return {str(i): n for i, n in rows}


def _decisions(session: Session, deal_findings: list[Finding]) -> list[dict[str, Any]]:
    """Every reviewer decision on the deal's findings, oldest first, as the finding page's decision history shows them."""
    public = {f.id: f.public_id for f in deal_findings}
    reviews = shown_reviews(list(session.execute(
        select(FindingReview).where(FindingReview.finding_id.in_(list(public)))
        .order_by(FindingReview.created_at, FindingReview.id)).scalars())) if public else []  # fmt: skip
    names = _names(
        session,
        {str(r.reviewer_id) for r in reviews} | {str(r.escalated_to) for r in reviews if r.escalated_to},
    )
    return [{
        "finding": public[r.finding_id], "at": r.created_at.isoformat(), "decision": r.decision,
        "by": names.get(str(r.reviewer_id), "a reviewer"), "note": r.note, "reason_code": r.reason_code,
        "escalated_to": names.get(str(r.escalated_to)) if r.escalated_to else None,
    } for r in reviews]  # fmt: skip


def collect(session: Session, deal: Deal) -> PackData:
    current = session.get(DealCurrent, deal.id)
    dealer = session.get(Dealer, deal.dealer_id)
    rows = list(
        session.execute(
            select(DealEvent).where(DealEvent.deal_id == deal.id).order_by(DealEvent.seq)
        ).scalars()
    )
    if not rows:
        raise ValidationFailed("This deal has no events, so there is nothing to export.")
    chain = verify_events(rows)
    by_version: dict[int, DealVersion] = {}
    for v in session.execute(
        select(DealVersion).where(DealVersion.deal_id == deal.id).order_by(DealVersion.seq)
    ).scalars():
        if v.version_no > 0:
            by_version[v.version_no] = v  # the last row of each version
    versions = []
    for no, v in sorted(by_version.items()):
        fin = v.state.get("finance", {})
        versions.append({"version": no, "seq": v.seq, "apr": fin.get("apr"), "term_months": fin.get("term_months"),
                         "amount_financed": v.computed.get("amount_financed"),
                         "monthly_payment": v.computed.get("monthly_payment"),
                         "total_of_payments": v.computed.get("total_of_payments")})  # fmt: skip
    findings = []
    rule_versions: set[str] = set()
    deal_findings = list(
        session.execute(
            select(Finding).where(Finding.deal_id == deal.id).order_by(Finding.public_id)
        ).scalars()
    )
    for f in deal_findings:
        rv = session.get(RuleVersion, f.rule_version_id)
        card = cs.RuleCard.model_validate(rv.definition) if rv else None
        ref = f"{f.rule_key} v{rv.version_no}" if rv else f.rule_key
        rule_versions.add(ref)
        findings.append({
            "id": f.public_id, "title": f.title, "severity": f.severity, "lane": f.lane, "label": f.label,
            "status": f.status, "rule": ref, "explanation": f.explanation, "exposure": _money(f.exposure_usd),
            "effective_from": rv.effective_from.isoformat() if rv else None,
            "citations": [{"document": c.document_external_id, "section": c.section_ref, "quote": c.quote}
                          for c in (card.citations if card else [])],
        })  # fmt: skip
    audits = list(session.execute(select(AuditLog).where(AuditLog.entity_type == "deal", AuditLog.entity_id == deal.id,
                                                         AuditLog.action.in_(PRECHECK_ACTIONS))
                                  .order_by(AuditLog.at, AuditLog.id)).scalars())  # fmt: skip
    names = _names(session, {a.actor_id for a in audits if a.actor_id})
    prechecks = [{
        "at": a.at.isoformat(), "action": a.action, "actor": names.get(a.actor_id or "", a.actor_id or "system"),
        "status": (a.after or {}).get("status"), "rule_keys": (a.after or {}).get("rule_keys") or (a.after or {}).get("red")
        or (a.after or {}).get("resolved") or [], "reason": (a.after or {}).get("reason"), "hash": a.hash,
    } for a in audits]  # fmt: skip
    decisions = _decisions(session, deal_findings)
    proof = deal_inclusion(session, deal.dealer_group_id, deal.id)
    merkle = None
    if proof is not None:
        merkle = {
            "algorithm": ALGORITHM, "checkpoint_id": str(proof.checkpoint_id) if proof.checkpoint_id else None,
            "up_to_global_position": proof.up_to_global_position, "merkle_root": proof.merkle_root,
            "leaf": proof.leaf, "leaf_index": proof.index, "leaf_count": proof.leaf_count,
            "proof": [{"sibling": s, "side": side} for s, side in proof.proof],
            "verified": root_from_proof(proof.leaf, proof.proof) == proof.merkle_root and proof.stored_root_matches,
        }  # fmt: skip
    state = by_version[max(by_version)].state if by_version else {}
    veh = state.get("vehicle") or {}
    return PackData(
        deal_number=deal.deal_number,
        dealer=f"{dealer.name}, {dealer.city}" if dealer and dealer.city else (dealer.name if dealer else ""),
        customer_initials=(current.customer_initials if current else None) or "",
        status=current.status if current else "",
        rule_versions=sorted(rule_versions),
        decisions=decisions,
        vehicle=" ".join(
            str(x) for x in (veh.get("year"), veh.get("make"), veh.get("model"), veh.get("trim")) if x
        )
        + (f" ({veh.get('condition')})" if veh.get("condition") else ""),
        versions=versions,
        findings=findings,
        prechecks=prechecks,
        events=[
            {
                "seq": e.seq,
                "at": e.occurred_at.isoformat(),
                "type": e.event_type,
                "hash": e.hash,
                "prev_hash": e.prev_hash,
            }
            for e in rows
        ],
        chain={
            "status": chain.status,
            "events": len(rows),
            "checked": chain.checked,
            "head_hash": rows[-1].hash,
            "head_seq": rows[-1].seq,
            "algorithm": "sha256 over RFC 8785 canonical JSON, linked by prev_hash",
        },
        merkle=merkle,
    )


# --- the ZIP -------------------------------------------------------------------------------------------------------


def _zip(files: list[tuple[str, bytes]]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files:
            info = zipfile.ZipInfo(name, date_time=ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, data)
    return buf.getvalue()


@dataclass(frozen=True)
class Built:
    pack_id: UUID
    created_at: datetime
    retain_until: datetime
    zip_bytes: bytes
    manifest: dict[str, Any]


def build(
    data: PackData, *, pack_id: UUID, created_at: datetime, retain_until: datetime, created_by: str
) -> Built:
    from app.evidence.pdf import render

    pdf = render(
        data, pack_id=str(pack_id), created_at=created_at, retain_until=retain_until, created_by=created_by
    )
    manifest: dict[str, Any] = {
        "format": FORMAT, "pack_id": str(pack_id), "deal_id": data.deal_number,
        "created_at": created_at.isoformat(), "created_by": created_by, "retain_until": retain_until.isoformat(),
        "files": [{"name": PDF, "sha256": sha256(pdf), "bytes": len(pdf)}],
        "chain": data.chain, "merkle": data.merkle, "rule_versions": data.rule_versions,
        "findings": [f["id"] for f in data.findings],
        "decisions": [{"finding": d["finding"], "decision": d["decision"], "at": d["at"]} for d in data.decisions],
        "prechecks": [{"action": p["action"], "at": p["at"], "hash": p["hash"]} for p in data.prechecks],
    }  # fmt: skip
    manifest_bytes = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode()
    sums = f"{sha256(pdf)}  {PDF}\n{sha256(manifest_bytes)}  {MANIFEST}\n".encode()
    return Built(
        pack_id,
        created_at,
        retain_until,
        _zip([(PDF, pdf), (MANIFEST, manifest_bytes), (SUMS, sums)]),
        manifest,
    )


def export(session: Session, deal: Deal, user_id: UUID) -> EvidencePack:
    """Build, store with retention, record, and log EVIDENCE_PACK_EXPORTED. The caller's transaction commits."""
    user = session.get(User, user_id)
    created_by = user.display_name if user else str(user_id)
    data = collect(session, deal)
    now = clock.now()
    built = build(data, pack_id=new_id(), created_at=now, created_by=created_by,
                  retain_until=add_years(now, get_settings().evidence_retention_years))  # fmt: skip
    bucket = storage.evidence_bucket()
    key = f"evidence/{deal.dealer_group_id}/{deal.deal_number}/{built.pack_id}.zip"
    version = storage.put_retained(bucket, key, built.zip_bytes, "application/zip", built.retain_until)
    pack = EvidencePack(
        id=built.pack_id, dealer_group_id=deal.dealer_group_id, deal_id=deal.id, bucket=bucket, object_key=key,
        object_version_id=version, zip_sha256=sha256(built.zip_bytes), size_bytes=len(built.zip_bytes),
        manifest=built.manifest, head_hash=data.chain["head_hash"],
        merkle_root=data.merkle["merkle_root"] if data.merkle else None, retain_until=built.retain_until,
        created_by=user_id, created_at=now,
    )  # fmt: skip
    session.add(pack)
    session.flush()
    audit.append_sync(session, audit.AuditEntry(
        action="EVIDENCE_PACK_EXPORTED", actor_type="user", actor_id=str(user_id), dealer_group_id=deal.dealer_group_id,
        entity_type="deal", entity_id=deal.id, after={
            "pack_id": str(pack.id), "zip_sha256": pack.zip_sha256, "object_key": key, "object_version_id": version,
            "retain_until": built.retain_until.isoformat(), "head_hash": pack.head_hash, "merkle_root": pack.merkle_root,
            "findings": len(data.findings), "events": len(data.events)},
    ))  # fmt: skip
    return pack


def report(session: Session, deal: Deal, user_id: UUID) -> bytes:
    """The shareable deal report PDF (not stored, not retained); logs DEAL_REPORT_EXPORTED in the audit chain."""
    from app.evidence.pdf import render

    user = session.get(User, user_id)
    created_by = user.display_name if user else str(user_id)
    data = collect(session, deal)
    pdf = render(data, pack_id=deal.deal_number, created_at=clock.now(), retain_until=None, created_by=created_by,
                 report=True)  # fmt: skip
    audit.append_sync(session, audit.AuditEntry(
        action="DEAL_REPORT_EXPORTED", actor_type="user", actor_id=str(user_id), dealer_group_id=deal.dealer_group_id,
        entity_type="deal", entity_id=deal.id,
        after={"pdf_sha256": sha256(pdf), "bytes": len(pdf), "findings": len(data.findings)},
    ))  # fmt: skip
    return pdf


# --- verification -----------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    detail: str


@dataclass(frozen=True)
class Verification:
    status: str  # verified | mismatch
    checks: list[Check]
    verified_at: datetime


def _short(h: str | None) -> str:
    return f"{h[:12]}…" if h else "none"


def check_zip(zip_bytes: bytes, manifest: dict[str, Any]) -> list[Check]:
    """The files inside the ZIP against SHA256SUMS, the manifest inside against the recorded one."""
    try:
        z = zipfile.ZipFile(io.BytesIO(zip_bytes))
        files = {n: z.read(n) for n in z.namelist()}
    except (zipfile.BadZipFile, KeyError) as exc:
        return [Check("Files", False, f"The stored object is not a readable ZIP ({exc}).")]
    missing = [n for n in (PDF, MANIFEST, SUMS) if n not in files]
    if missing:
        return [Check("Files", False, f"Missing from the pack: {', '.join(missing)}.")]
    sums = {}
    for line in files[SUMS].decode(errors="replace").splitlines():
        digest, _, name = line.partition("  ")
        sums[name.strip()] = digest.strip()
    bad = [n for n in (PDF, MANIFEST) if sha256(files[n]) != sums.get(n)]
    listed = {f["name"]: f["sha256"] for f in manifest.get("files", [])}
    if listed.get(PDF) != sha256(files[PDF]):
        bad.append(f"{PDF} (manifest)")
    try:
        inner = json.loads(files[MANIFEST])
    except ValueError:
        inner = None
    out = [Check("Files", not bad, "Every file matches SHA256SUMS and the manifest." if not bad
                 else f"SHA-256 does not match for: {', '.join(sorted(set(bad)))}.")]  # fmt: skip
    out.append(Check("Manifest", inner == manifest, "The manifest in the pack equals the one recorded at export."
                     if inner == manifest else "The manifest in the pack differs from the one recorded at export."))  # fmt: skip
    return out


def verify(session: Session, pack: EvidencePack) -> Verification:
    checks: list[Check] = []
    try:
        stored, version = storage.get_latest(pack.bucket, pack.object_key)
    except Exception as exc:
        stored, version = b"", None
        checks.append(
            Check("Stored object", False, f"The pack could not be read from storage ({type(exc).__name__}).")
        )
    if stored:
        digest = sha256(stored)
        same = digest == pack.zip_sha256
        detail = (f"SHA-256 {_short(digest)} matches the hash recorded at export." if same else
                  f"The current object (version {version or 'unknown'}) hashes to {_short(digest)}, not the "
                  f"{_short(pack.zip_sha256)} recorded at export.")  # fmt: skip
        checks.append(Check("Stored object", same, detail))
        checks += check_zip(stored, pack.manifest)
    until = storage.retention(pack.bucket, pack.object_key, pack.object_version_id)
    kept = until is not None and until >= pack.retain_until - timedelta(seconds=1)
    checks.append(Check("Retention", kept, f"The exported version is locked until {until.date().isoformat()}." if kept and until
                        else "The exported version has no retention date in storage."))  # fmt: skip
    rows = list(
        session.execute(
            select(DealEvent).where(DealEvent.deal_id == pack.deal_id).order_by(DealEvent.seq)
        ).scalars()
    )
    chain = pack.manifest.get("chain", {})
    upto = [e for e in rows if e.seq <= int(chain.get("head_seq", 0))]
    result = verify_events(upto)
    head_ok = result.status == "verified" and bool(upto) and upto[-1].hash == pack.head_hash
    checks.append(Check("Deal hash chain", head_ok, f"{len(upto)} events re-hashed; the head is still {_short(pack.head_hash)}."
                        if head_ok else f"The deal's event chain no longer matches the export ({result.reason or 'head hash differs'})."))  # fmt: skip
    merkle = pack.manifest.get("merkle")
    if merkle:
        proof = [(p["sibling"], p["side"]) for p in merkle.get("proof", [])]
        root_ok = root_from_proof(pack.head_hash, proof) == merkle.get("merkle_root") == pack.merkle_root
        checks.append(Check("Merkle proof", root_ok, f"The head hash plus {len(proof)} sibling hashes give root "
                            f"{_short(pack.merkle_root)}." if root_ok else "The Merkle proof does not lead to the recorded root."))  # fmt: skip
    ok = all(c.ok for c in checks)
    return Verification("verified" if ok else "mismatch", checks, clock.now())


def get_pack(session: Session, pack_id: UUID) -> EvidencePack:
    pack = session.get(EvidencePack, pack_id)
    if pack is None:
        raise NotFound(f"Evidence pack {pack_id} was not found.")
    return pack


# --- tamper demo -------------------------------------------------------------------------------------------------------


def tamper(pack: EvidencePack) -> str | None:
    """Put a changed copy of the pack on top of the locked original (one byte of the PDF's text differs). The original
    version stays: object lock refuses to delete or overwrite it before its retain-until date."""
    original = storage.get_version(pack.bucket, pack.object_key, pack.object_version_id)
    z = zipfile.ZipFile(io.BytesIO(original))
    files = [(n, z.read(n)) for n in z.namelist()]
    changed = [(n, d + b"\n% edited after export\n" if n == PDF else d) for n, d in files]
    return storage.put_version(pack.bucket, pack.object_key, _zip(changed), "application/zip")


def restore(pack: EvidencePack) -> int:
    """Delete every version on top of the exported one. Returns how many were removed."""
    removed = 0
    for v in storage.versions(pack.bucket, pack.object_key):
        if v != pack.object_version_id:
            storage.delete_version(pack.bucket, pack.object_key, v)
            removed += 1
    return removed
