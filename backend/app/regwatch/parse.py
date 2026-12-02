"""Text extraction (spec 11.2): selectolax (lexbor) for HTML, Federal Register XML or HTML, pdfplumber for PDF.
Normalised to NFKC with runs of spaces collapsed and paragraph breaks kept."""

from __future__ import annotations

import io
import re
import unicodedata

from selectolax.lexbor import LexborHTMLParser

PARSER_VERSION = "dealtrace-parse-1"
_SPACES = re.compile("[ \t\u00a0]+")  # spaces, tabs and no-break spaces
_BLANKS = re.compile(r"\n{3,}")


def normalise(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).replace("\r\n", "\n").replace("\r", "\n")
    lines = [_SPACES.sub(" ", line).strip() for line in text.split("\n")]
    return _BLANKS.sub("\n\n", "\n".join(lines)).strip()


def _paragraphs(node: object) -> list[str]:
    from selectolax.lexbor import LexborNode

    assert isinstance(node, LexborNode)
    out = []
    for p in node.css("p, h1, h2, h3, h4, h5, h6, li"):
        t = p.text(separator=" ").strip()
        if t:
            out.append(t)
    return out


def leginfo_section(html: str, section: str) -> str:
    """The section's own text from a leginfo codes_displaySection page: from 'NNNN.' to the history note,
    without the division/part/title headings above it."""
    tree = LexborHTMLParser(html)
    node = tree.css_first("#codeLawSectionNoHead") or tree.css_first(".displaycodeleftmargin")
    if node is None:
        return ""
    paras = _paragraphs(node)
    start = next((i for i, t in enumerate(paras) if t.startswith(f"{section}.") or t == section), None)
    if start is None:
        full = normalise(node.text(separator="\n"))
        i = full.find(f"{section}.")
        return full[i:] if i >= 0 else full
    body = paras[start:]
    # leginfo puts the section number in its own heading; join it to the first paragraph.
    if body and body[0].rstrip(".") == section and len(body) > 1:
        body = [f"{section}. {body[1]}", *body[2:]]
    # The history note ("(Amended by Stats. 2024, Ch. 853 ... Effective January 1, 2025.)") sits in an <i>
    # outside the paragraphs; keep it, it dates the text.
    for note in node.css("i"):
        parent = note.parent
        t = " ".join(note.text(separator=" ").split())
        if (parent is None or parent.tag != "p") and "Stats." in t and t not in body:
            body.append(t)
    return normalise("\n\n".join(body))


def leginfo_bill(html: str) -> str:
    tree = LexborHTMLParser(html)
    node = tree.css_first("#bill_all") or tree.css_first("#bill") or tree.body
    return normalise("\n\n".join(_paragraphs(node))) if node is not None else ""


def html_text(html: str) -> str:
    tree = LexborHTMLParser(html)
    for bad in tree.css("script, style, nav, header, footer"):
        bad.decompose()
    node = tree.body or tree.root
    if node is None:
        return ""
    paras = _paragraphs(node)
    return normalise("\n\n".join(paras)) if paras else normalise(node.text(separator="\n"))


def pdf_text(data: bytes) -> str:
    import pdfplumber

    with pdfplumber.open(io.BytesIO(data)) as pdf:
        return normalise("\n\n".join(page.extract_text() or "" for page in pdf.pages))


def extract(content: bytes, mime_type: str, *, kind: str = "generic", section: str | None = None) -> str:
    if mime_type == "application/pdf":
        return pdf_text(content)
    text = content.decode("utf-8", errors="replace")
    if kind == "leginfo_section" and section:
        return leginfo_section(text, section)
    if kind == "leginfo_bill":
        return leginfo_bill(text)
    if mime_type in ("text/plain", "text/markdown"):
        return normalise(text)
    return html_text(text)
