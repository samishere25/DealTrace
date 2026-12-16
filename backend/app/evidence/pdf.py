"""evidence.pdf, drawn with reportlab (built-in Helvetica and Courier, so no font files are needed).

Sections: deal summary, findings (law quoted, rule version), pre-sign warnings and overrides, event timeline, and the
hash chain with the Merkle inclusion proof. Customers appear by initials only. Times are America/Los_Angeles.
"""

from __future__ import annotations

import io
from datetime import datetime
from decimal import Decimal
from typing import Any
from xml.sax.saxutils import escape
from zoneinfo import ZoneInfo

from reportlab.lib import colors
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.evidence.service import PackData

PT = ZoneInfo("America/Los_Angeles")
DASH = "–"  # noqa: RUF001  (an en dash, shown for a missing value)
INK, MUTED, RULE, SOFT = (
    colors.HexColor("#1F2328"),
    colors.HexColor("#59636E"),
    colors.HexColor("#D1D9E0"),
    colors.HexColor("#F6F8FA"),
)
SEVERITY = {"critical": "Critical", "high": "High", "medium": "Medium", "low": "Low"}
DECISION = {
    "in_review": "In review",
    "confirmed": "Fix before funding",
    "escalated": "Escalated",
    "dismissed": "Dismissed",
    "accepted": "Approved",
    "remediated": "Fixed on the deal",
    "legal_note": "Legal note",
}
ACTION = {
    "PRECHECK_RUN": "Check run",
    "PRECHECK_RESOLVED": "Warnings resolved",
    "PRECHECK_OVERRIDDEN": "Override",
}

_base = getSampleStyleSheet()
H1 = ParagraphStyle(
    "h1",
    parent=_base["Heading1"],
    fontName="Helvetica-Bold",
    fontSize=16,
    leading=20,
    textColor=INK,
    spaceAfter=2,
)
H2 = ParagraphStyle("h2", parent=_base["Heading2"], fontName="Helvetica-Bold", fontSize=11.5, leading=14, textColor=INK,
                    spaceBefore=12, spaceAfter=5)  # fmt: skip
BODY = ParagraphStyle("body", fontName="Helvetica", fontSize=8.5, leading=11, textColor=INK)
SMALL = ParagraphStyle("small", parent=BODY, fontSize=7.5, leading=9.5, textColor=MUTED)
QUOTE = ParagraphStyle("quote", parent=BODY, fontName="Helvetica-Oblique", leftIndent=8, textColor=INK)
MONO = ParagraphStyle("mono", parent=BODY, fontName="Courier", fontSize=7, leading=8.5)


def when(iso: str | datetime) -> str:
    at = iso if isinstance(iso, datetime) else datetime.fromisoformat(iso)
    return at.astimezone(PT).strftime("%b %d, %Y, %I:%M %p").replace(" 0", " ")


def usd(v: Any) -> str:
    return DASH if v is None else f"${Decimal(str(v)):,.2f}"


def p(text: Any, style: ParagraphStyle = BODY) -> Paragraph:
    return Paragraph(escape(str(text if text is not None else DASH)), style)


def table(rows: list[list[Any]], widths: list[float], header: bool = True) -> Table:
    t = Table(rows, colWidths=widths, repeatRows=1 if header else 0, hAlign="LEFT")
    style = [("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEBELOW", (0, 0), (-1, -1), 0.4, RULE),
             ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
             ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4)]  # fmt: skip
    if header:
        style += [("BACKGROUND", (0, 0), (-1, 0), SOFT)]
    t.setStyle(TableStyle(style))
    return t


def _head(cells: list[str]) -> list[Paragraph]:
    return [Paragraph(f"<b>{escape(c)}</b>", SMALL) for c in cells]


def render(
    data: PackData,
    *,
    pack_id: str,
    created_at: datetime,
    retain_until: datetime | None,
    created_by: str,
    report: bool = False,
) -> bytes:
    """The evidence pack PDF. With report=True: the shareable deal report (same summary, findings, decisions and
    pre-sign record, without the event hashes and Merkle proof, and not stored or retained)."""
    buf = io.BytesIO()
    kind = "Deal report" if report else "Evidence pack"
    doc = SimpleDocTemplate(buf, pagesize=LETTER, leftMargin=0.7 * inch, rightMargin=0.7 * inch, topMargin=0.7 * inch,
                            bottomMargin=0.7 * inch, title=f"{kind} {data.deal_number}", author="DealTrace",
                            subject=f"{kind} {pack_id}", creator="DealTrace")  # fmt: skip
    width = doc.width
    if report:
        byline = (f"Generated {when(created_at)} by {created_by}. A working copy for sharing: it is not stored or "
                  "retained. For the tamper-evident record, export an evidence pack.")  # fmt: skip
    else:
        byline = f"Pack {pack_id} · exported {when(created_at)} by {created_by} · retained until {when(retain_until or created_at)}"
    story: list[Any] = [
        p(f"{kind} · {data.deal_number}", H1),
        p(byline, SMALL),
        Spacer(1, 6),
        p("DealTrace flags; a person decides. Law text is quoted for review and is not legal advice. Every finding is "
          "a potential issue for human review.", SMALL),
    ]  # fmt: skip

    story.append(p("Deal summary", H2))
    summary = [["Dealer", data.dealer], ["Customer", f"{data.customer_initials} (initials only)"],
               ["Vehicle", data.vehicle], ["Status", data.status.replace("_", " ")],
               ["Findings", f"{len(data.findings)} ({sum(1 for f in data.findings if f['status'] in ('open', 'in_review', 'confirmed', 'escalated'))} open)"]]  # fmt: skip
    story.append(
        table([[p(k, SMALL), p(v)] for k, v in summary], [1.3 * inch, width - 1.3 * inch], header=False)
    )
    if data.versions:
        story.append(Spacer(1, 8))
        rows = [_head(["Version", "APR", "Term", "Amount financed", "Monthly payment", "Total of payments"])]
        rows += [[p(f"v{v['version']}"), p(f"{v['apr']}%" if v["apr"] else DASH), p(f"{v['term_months']} mo" if v["term_months"] else DASH),
                  p(usd(v["amount_financed"])), p(usd(v["monthly_payment"])), p(usd(v["total_of_payments"]))]
                 for v in data.versions]  # fmt: skip
        story.append(table(rows, [0.8 * inch, 0.8 * inch, 0.8 * inch] + [(width - 2.4 * inch) / 3] * 3))

    story.append(p("Findings", H2))
    if not data.findings:
        story.append(p("No findings on this deal.", SMALL))
    for f in data.findings:
        block: list[Any] = [
            p(f"{f['id']} · {SEVERITY.get(f['severity'], f['severity'])} · {f['title']}", ParagraphStyle("fh", parent=BODY, fontName="Helvetica-Bold")),
            p(f"{f['label']} · status {f['status'].replace('_', ' ')} · rule {f['rule']}"
              + (f" (effective {f['effective_from']})" if f.get("effective_from") else "")
              + (f" · exposure {usd(f['exposure'])}" if f.get("exposure") else ""), SMALL),
        ]  # fmt: skip
        if f.get("explanation"):
            block.append(p(f["explanation"]))
        for c in f["citations"]:
            block.append(p(f"{c['document']} {c['section']}", SMALL))
            block.append(p(f"“{c['quote']}”", QUOTE))
        block.append(Spacer(1, 7))
        story.append(KeepTogether(block))

    story.append(p("Review decisions", H2))
    if not data.decisions:
        story.append(p("No reviewer has decided on these findings yet.", SMALL))
    else:
        rows = [_head(["Time", "Finding", "Decision", "By", "Note"])]
        for d in data.decisions:
            decision = DECISION.get(d["decision"], d["decision"].replace("_", " "))
            if d.get("escalated_to"):
                decision = f"{decision} to {d['escalated_to']}"
            note = d.get("note") or DASH
            if d.get("reason_code"):
                note = f"{note} (reason: {d['reason_code'].replace('_', ' ')})"
            rows.append([p(when(d["at"]), SMALL), p(d["finding"]), p(decision), p(d["by"]), p(note)])
        story.append(table(rows, [1.35 * inch, 0.6 * inch, 1.3 * inch, 0.95 * inch, width - 4.2 * inch]))

    story.append(p("Pre-sign warnings and overrides", H2))
    if not data.prechecks:
        story.append(p("The pre-signing guard was not run on this deal.", SMALL))
    else:
        rows = [_head(["Time", "Event", "By", "Result", "Rules / reason"])]
        for c in data.prechecks:
            detail = ", ".join(c["rule_keys"]) or "no warnings"
            if c.get("reason"):
                detail = f"{detail}. Reason: {c['reason']}"
            rows.append([p(when(c["at"]), SMALL), p(ACTION.get(c["action"], c["action"])), p(c["actor"]),
                         p((c.get("status") or DASH).upper()), p(detail)])  # fmt: skip
        story.append(table(rows, [1.35 * inch, 1.05 * inch, 0.95 * inch, 0.6 * inch, width - 3.95 * inch]))

    if report:
        story.append(p("Event timeline", H2))
        rows = [_head(["Seq", "Time", "Event"])]
        rows += [[p(e["seq"]), p(when(e["at"]), SMALL), p(e["type"])] for e in data.events]
        story.append(table(rows, [0.4 * inch, 1.6 * inch, width - 2.0 * inch]))
        chain = data.chain
        story.append(Spacer(1, 4))
        story.append(
            p(
                f"Event chain checked when this report was generated: {chain['status']}, {chain['events']} events.",
                SMALL,
            )
        )
        _build(doc, story, f"DealTrace deal report · {data.deal_number} · synthetic data")
        return buf.getvalue()

    story.append(p("Event timeline", H2))
    rows = [_head(["Seq", "Time", "Event", "Hash"])]
    rows += [[p(e["seq"]), p(when(e["at"]), SMALL), p(e["type"]), p(e["hash"], MONO)] for e in data.events]
    story.append(table(rows, [0.4 * inch, 1.35 * inch, 1.75 * inch, width - 3.5 * inch]))

    story.append(p("Hash chain and Merkle proof", H2))
    chain = data.chain
    story.append(p(f"Event chain: {chain['status']}, {chain['events']} events, {chain['algorithm']}."))
    story.append(p(f"Head (seq {chain['head_seq']}): {chain['head_hash']}", MONO))
    m = data.merkle
    if m:
        cp = (
            f"checkpoint {m['checkpoint_id']}"
            if m["checkpoint_id"]
            else "a root computed at export (no checkpoint covered the deal yet)"
        )
        story.append(Spacer(1, 4))
        story.append(p(f"{m['algorithm']}: the deal head is leaf {m['leaf_index']} of {m['leaf_count']} deal heads in {cp}, "
                       f"up to global position {m['up_to_global_position']}. Proof {'verified' if m['verified'] else 'NOT verified'}."))  # fmt: skip
        story.append(p(f"Merkle root: {m['merkle_root']}", MONO))
        rows = [_head(["Step", "Sibling side", "Sibling hash"])]
        rows += [[p(i + 1), p(s["side"]), p(s["sibling"], MONO)] for i, s in enumerate(m["proof"])]
        story.append(table(rows, [0.5 * inch, 0.9 * inch, width - 1.4 * inch]))
        story.append(p("To check: start from the head hash; for each step, hash the pair with SHA-256 (sibling first when "
                       "it is on the left); the result must equal the Merkle root.", SMALL))  # fmt: skip

    _build(doc, story, f"DealTrace evidence pack {pack_id} · {data.deal_number} · synthetic data")
    return buf.getvalue()


def _build(doc: SimpleDocTemplate, story: list[Any], footer_text: str) -> None:
    def footer(canvas: Any, d: Any) -> None:
        canvas.saveState()
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(MUTED)
        canvas.drawString(d.leftMargin, 0.45 * inch, footer_text)
        canvas.drawRightString(d.leftMargin + d.width, 0.45 * inch, f"Page {d.page}")
        canvas.restoreState()

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
