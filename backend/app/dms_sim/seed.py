"""`dealtrace seed` and synthetic jobs (spec 14.3, SYNTHETIC_DATA_SPEC 1).

The tenant, users and API client are created as dealtrace_owner. Deal events go through POST /api/v1/ingest/events
exactly like a real DMS. The answer key (synthetic_batches, injected_issues) is written through dealtrace_sim,
which can insert it but never read it back.
"""

from __future__ import annotations

import hashlib
import json
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
import structlog
from sqlalchemy import select, text

from app.auth.admin import create_or_grant
from app.auth.models import ApiClient, User
from app.core.config import Settings
from app.core.db import new_id, sync_tenant_session
from app.core.security import sha256_token
from app.tenancy.models import Dealer, DealerGroup

log = structlog.get_logger(__name__)
BACKEND = Path(__file__).resolve().parents[2]
GROUP_NAME = "Harborline Auto Group"
GENERATOR_VERSION = "2.0.0"
# Each demo sign-in is named after its role, so the address says what the person may do.
DEMO_USERS = (
    ("compliance@harborline.example", "Priya Shah", "compliance_officer", None),
    ("auditor@harborline.example", "Marcus Reed", "auditor", None),
    ("fimanager@harborline.example", "Jordan Lee", "fi_manager", "Harborline Motors San Jose"),
    ("legal@harborline.example", "Dana Brooks", "legal_reviewer", None),
    ("admin@harborline.example", "Alex Morgan", "admin", None),
)
# Addresses the demo users had before. An existing database moves them to the role addresses, keeping each user's
# id and so their decisions and audit history.
FORMER_EMAILS = {
    "priya.shah@harborline.example": "compliance@harborline.example",
    "marcus.reed@harborline.example": "auditor@harborline.example",
    "jordan.lee@harborline.example": "fimanager@harborline.example",
    "dana.brooks@harborline.example": "legal@harborline.example",
    "alex.morgan@harborline.example": "admin@harborline.example",
}
SIM_CLIENT_NAME = "dms_simulator"
POST_CHUNK = 100
POST_THREADS = 6

Progress = Callable[[str, float], None]


@dataclass
class Tenant:
    group_id: UUID
    dealer_ids: dict[str, str]  # rooftop code -> dealer UUID


@dataclass
class PostReport:
    created: int = 0
    duplicates: int = 0
    errors: int = 0
    deal_ids: dict[str, str] = field(default_factory=dict)
    first_errors: list[str] = field(default_factory=list)


def ensure_tenant(settings: Settings) -> Tenant:
    """Idempotent: the group, five rooftops, demo users and the simulator API client."""
    from app.finance.tax import reference_dealers

    password = settings.demo_password.get_secret_value()
    if not password:
        raise RuntimeError("DEMO_PASSWORD is not set. Run `make secrets`.")
    api_key = settings.ingest_api_key.get_secret_value()
    if not api_key:
        raise RuntimeError("INGEST_API_KEY is not set. Run `make secrets`.")
    with sync_tenant_session(None, role="owner") as s:
        group = s.execute(select(DealerGroup).where(DealerGroup.name == GROUP_NAME)).scalar_one_or_none()
        if group is None:
            group = DealerGroup(id=new_id(), name=GROUP_NAME)
            s.add(group)
            s.flush()
        dealer_ids: dict[str, str] = {}
        for row in reference_dealers():
            d = s.execute(
                select(Dealer).where(Dealer.dealer_group_id == group.id, Dealer.name == row["name"])
            ).scalar_one_or_none()
            if d is None:
                d = Dealer(id=new_id(), dealer_group_id=group.id, name=row["name"], city=row["city"], state_code="CA",
                           license_no=f"SYN-{row['dealer_code']}")  # fmt: skip
                s.add(d)
                s.flush()
            dealer_ids[row["dealer_code"]] = str(d.id)
        for former, email in FORMER_EMAILS.items():
            user = s.execute(select(User).where(User.email == former)).scalar_one_or_none()
            if user is not None and s.execute(select(User.id).where(User.email == email)).first() is None:
                user.email = email
                s.flush()
        for email, name, role, dealer in DEMO_USERS:
            create_or_grant(s, email=email, display_name=name, password=password, role=role,
                            dealer_name=dealer, group_name=None if dealer else GROUP_NAME)  # fmt: skip
        key_hash = sha256_token(api_key)
        client = s.execute(
            select(ApiClient).where(ApiClient.dealer_group_id == group.id, ApiClient.name == SIM_CLIENT_NAME)
        ).scalar_one_or_none()
        if client is None:
            s.add(
                ApiClient(
                    id=new_id(),
                    dealer_group_id=group.id,
                    name=SIM_CLIENT_NAME,
                    key_hash=key_hash,
                    scopes=["events:write"],
                )
            )
        elif client.key_hash != key_hash:
            client.key_hash = key_hash  # INGEST_API_KEY was rotated in backend/.env
        return Tenant(group.id, dealer_ids)


def tenant_for_group(group_id: UUID) -> Tenant:
    """Rebuild the rooftop-code map for a group from its dealers' names (used by Celery jobs)."""
    from app.finance.tax import reference_dealers

    code_by_name = {r["name"]: r["dealer_code"] for r in reference_dealers()}
    with sync_tenant_session(group_id) as s:
        rows = s.execute(select(Dealer.id, Dealer.name)).all()
    return Tenant(group_id, {code_by_name[r.name]: str(r.id) for r in rows if r.name in code_by_name})


def apply_mix(cfg: dict[str, Any], mix: dict[str, float] | None) -> dict[str, Any]:
    """Settings from the Synthetic data page scale the calibrated assumptions (spec targets: VSC 45%, GAP 39%, 1.55
    products per deal, about 10.5% of deals with a planted issue). synthetic_v1 and the holdout never pass a mix."""
    if not mix:
        return cfg
    a = dict(cfg["A"])
    t = cfg["targets"]
    vsc0, gap0, ppd0 = (
        float(t[k]["value"]) for k in ("vsc_penetration", "gap_penetration", "products_per_deal")
    )
    vsc, gap = mix.get("vsc_rate", vsc0), mix.get("gap_rate", gap0)
    a["vsc_pen_gross"] = min(1.0, a["vsc_pen_gross"] * vsc / vsc0)
    a["gap_pen_of_eligible"] = min(1.0, a["gap_pen_of_eligible"] * gap / gap0)
    if "products_per_deal" in mix:
        factor = max(0.0, mix["products_per_deal"] - vsc - gap) / max(1e-9, ppd0 - vsc0 - gap0)
        for k in ("pen_paint_fabric", "pen_prepaid_maint", "pen_tire_wheel", "pen_theft"):
            a[k] = min(1.0, a[k] * factor)
    if "issue_rate" in mix:
        total = sum(a["plant_rates"].values())
        a["plant_rates"] = {k: r * mix["issue_rate"] / total for k, r in a["plant_rates"].items()}
    return {**cfg, "A": a}


def build_tables(
    tenant: Tenant, *, seed: int, deals: int, deal_start: int, with_hero: bool, batch_id: str,
    mix: dict[str, float] | None = None,
) -> dict[str, Any]:  # fmt: skip
    from app.dms_sim import batch, reference

    cfg = apply_mix(reference.load_cfg(BACKEND), mix)
    cfg["dealer_ids"] = tenant.dealer_ids
    return dict(batch.build(cfg, batch_id, seed, deals, deal_start, with_hero))  # type: ignore[no-untyped-call]


def _event_json(row: Any) -> dict[str, Any]:
    return {
        "deal_number": row.deal_number, "event_type": row.event_type, "payload": json.loads(row.payload_json),
        "occurred_at": row.occurred_at, "actor_type": row.actor_type, "actor_id": row.actor_id,
        "idempotency_key": row.idempotency_key, "source": row.source,
    }  # fmt: skip


def post_events(events_df: Any, settings: Settings, progress: Progress | None = None) -> PostReport:
    """POST every event to the ingestion API. Deals are spread over threads; each deal's events stay in order."""
    by_deal: dict[str, list[dict[str, Any]]] = {}
    for row in events_df.itertuples():
        by_deal.setdefault(row.deal_number, []).append(_event_json(row))
    lanes: list[list[dict[str, Any]]] = [[] for _ in range(POST_THREADS)]
    for i, dn in enumerate(sorted(by_deal)):
        lanes[i % POST_THREADS].extend(by_deal[dn])
    total = sum(len(v) for v in by_deal.values())
    report = PostReport()
    done = 0
    lock = threading.Lock()
    headers = {"X-API-Key": settings.ingest_api_key.get_secret_value()}
    url = settings.api_base_url.rstrip("/") + "/api/v1/ingest/events"

    def run(lane: list[dict[str, Any]]) -> None:
        nonlocal done
        with httpx.Client(timeout=120) as http:
            for start in range(0, len(lane), POST_CHUNK):
                chunk = lane[start : start + POST_CHUNK]
                r = http.post(url, json={"events": chunk}, headers=headers)
                r.raise_for_status()
                body = r.json()
                with lock:
                    report.created += body["created"]
                    report.duplicates += body["duplicates"]
                    report.errors += body["errors"]
                    for res, ev in zip(body["results"], chunk, strict=True):
                        if res.get("deal_id"):
                            report.deal_ids[ev["deal_number"]] = res["deal_id"]
                        if res["status"] == "error" and len(report.first_errors) < 10:
                            report.first_errors.append(
                                f"{ev['deal_number']} {ev['event_type']}: {res['error']}"
                            )
                    done += len(chunk)
                    fraction = done / max(total, 1)
                if progress:
                    progress("posting events", fraction)

    with ThreadPoolExecutor(max_workers=POST_THREADS) as pool:
        list(pool.map(run, [lane for lane in lanes if lane]))
    return report


def _calibration_sha() -> str:
    return hashlib.sha256((BACKEND / "data" / "calibration.yaml").read_bytes()).hexdigest()


def _value(v: Any) -> Any:
    """A label table cell as JSON can hold it: pandas turns a missing value into NaN (or NaT), which JSON has no
    spelling for, so those become None."""
    if v is None:
        return None
    try:
        if v != v:  # NaN and NaT are the only values not equal to themselves
            return None
    except (TypeError, ValueError):
        return v
    return v


def write_answer_key(tenant: Tenant, *, batch_label: str, seed: int, params: dict[str, Any], labels_df: Any,
                     deal_ids: dict[str, str]) -> int:  # fmt: skip
    """synthetic_batches + injected_issues through dealtrace_sim (INSERT only). Returns rows written."""
    batch_id = new_id()
    written = 0
    with sync_tenant_session(tenant.group_id, role="sim") as s:
        s.execute(
            text("""INSERT INTO synthetic_batches (id, dealer_group_id, generator_version, seed, params, calibration_sha256)
                    VALUES (:id, :g, :v, :seed, CAST(:params AS jsonb), :sha)"""),
            {"id": batch_id, "g": tenant.group_id, "v": GENERATOR_VERSION, "seed": seed,
             "params": json.dumps({**params, "label": batch_label}), "sha": _calibration_sha()},
        )  # fmt: skip
        for r in labels_df.itertuples():
            deal_id = deal_ids.get(r.deal_number)
            if deal_id is None:
                continue
            planted_seq = _value(r.planted_seq)
            exposure = _value(r.exposure_usd)
            details = {
                "label_id": _value(r.label_id), "kind": _value(r.kind), "variant": _value(r.variant),
                "expected_result": _value(r.expected_result),
                "planted_seq": None if planted_seq is None else int(planted_seq),
                "planted_event_type": _value(r.planted_event_type), "expected_severity": _value(r.expected_severity),
                "exposure_usd": None if exposure is None else str(Decimal(str(exposure)).quantize(Decimal("0.01"))),
                "fi_manager_ref": _value(r.fi_manager_ref), "batch_label": batch_label,
                **json.loads(_value(r.details) or "{}"),
            }  # fmt: skip
            s.execute(
                text("""INSERT INTO injected_issues (id, batch_id, dealer_group_id, deal_id, issue_type, expected_rule_key, details)
                        VALUES (:id, :b, :g, :d, :t, :k, CAST(:details AS jsonb))"""),
                {"id": new_id(), "b": batch_id, "g": tenant.group_id, "d": deal_id, "t": _value(r.issue_type),
                 "k": _value(r.expected_rule_key) or None, "details": json.dumps(details, default=str, allow_nan=False)},
            )  # fmt: skip
            written += 1
    return written


def next_deal_number(tenant: Tenant) -> int:
    with sync_tenant_session(tenant.group_id) as s:
        top = s.execute(
            text("SELECT max(substring(deal_number from 4)::int) FROM deals")
        ).scalar_one_or_none()
    return max(20000, (top or 0) + 1)


def generate_and_post(settings: Settings, tenant: Tenant, *, batch_label: str, seed: int, deals: int, with_hero: bool,
                      progress: Progress | None = None, mix: dict[str, float] | None = None) -> dict[str, Any]:  # fmt: skip
    start = 20000 if batch_label == "synthetic_v1" else next_deal_number(tenant)
    if progress:
        progress("generating deals", 0.0)
    tables = build_tables(
        tenant, seed=seed, deals=deals, deal_start=start, with_hero=with_hero, batch_id=batch_label, mix=mix
    )
    report = post_events(tables["events"], settings, progress)
    if progress:
        progress("writing the answer key", 1.0)
    issues = write_answer_key(tenant, batch_label=batch_label, seed=seed,
                              params={"deals": deals, "deal_start": start, "with_hero": with_hero},
                              labels_df=tables["labels"], deal_ids=report.deal_ids)  # fmt: skip
    return {
        "batch": batch_label, "deals_generated": len(tables["deals"]), "events": len(tables["events"]),
        "created": report.created, "duplicates": report.duplicates, "errors": report.errors,
        "issues_injected": issues, "first_errors": report.first_errors, "actual": actual_mix(tables),
        "deal_ids": sorted(report.deal_ids.values()),
    }  # fmt: skip


def actual_mix(tables: dict[str, Any]) -> dict[str, float]:
    """What the batch really looks like, to set beside the settings."""
    n = max(1, len(tables["deals"]))
    sold = tables["products"][tables["products"].sold]
    labels = tables["labels"]

    def pen(code: str) -> float:
        return float(sold[sold.product_code == code].deal_number.nunique() / n)

    return {
        "products_per_deal": round(len(sold) / n, 3), "vsc_rate": round(pen("VSC"), 4), "gap_rate": round(pen("GAP"), 4),
        "issue_rate": round(float(labels[labels.expected_result == "fire"].deal_number.nunique() / n), 4),
    }  # fmt: skip
