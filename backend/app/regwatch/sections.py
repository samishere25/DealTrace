"""Section splitting with character offsets into the extracted text (spec 11.2).

California code: the section itself (e.g. §1784.40) plus nested subdivisions (a), (1), (A), (i), each spanning
its own text and its children's. Federal documents: CFR sections (§ 463.4) and numbered headings."""

from __future__ import annotations

import re
from dataclasses import dataclass

ROMAN = {"i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x", "xi", "xii"}
# One or more markers at the start of a paragraph: "(a)", "(a) (1)", "(b)(2)(A)".
_LEAD = re.compile(r"^((?:\s*\((?:[a-z]{1,4}|\d{1,3}|[A-Z]{1,2})\))+)\s*")
_MARK = re.compile(r"\(([a-z]{1,4}|\d{1,3}|[A-Z]{1,2})\)")
_CFR = re.compile(r"^§\s?(\d+\.\d+[a-z]?)\s+(.*)$")
_HISTORY_NOTE = re.compile(r"\n\n\((?:Added|Amended|Repealed)[^\n]*Stats\.[^\n]*\)\s*$")


@dataclass(frozen=True)
class Section:
    ref: str
    parent_ref: str | None
    heading: str | None
    char_start: int
    char_end: int

    def text(self, full: str) -> str:
        return full[self.char_start : self.char_end]


def _level(token: str, depth_path: list[tuple[int, str]]) -> int:
    if token.isdigit():
        return 2
    if token.isupper():
        return 3
    # (i) after (h) is the letter i; (i) under an (A) is roman.
    if token in ROMAN and depth_path and depth_path[-1][0] >= 3:
        return 4
    return 1


def _paragraph_spans(text: str) -> list[tuple[int, int]]:
    spans, pos = [], 0
    for block in text.split("\n\n"):
        start = text.index(block, pos) if block else pos
        spans.append((start, start + len(block)))
        pos = start + len(block)
    return spans


def split_ca_section(section_number: str, text: str) -> list[Section]:
    root = f"§{section_number}"
    out = [Section(root, None, None, 0, len(text))]
    path: list[tuple[int, str]] = []  # (level, ref) of the open subdivision chain
    open_starts: dict[str, int] = {}
    order: list[str] = []
    parents: dict[str, str | None] = {}
    for start, end in _paragraph_spans(text):
        para = text[start:end]
        if start == 0 and para.startswith(f"{section_number}."):
            para_body = para[len(section_number) + 1 :].lstrip()
            offset = start + (len(para) - len(para_body))
        else:
            para_body, offset = para, start
        lead = _LEAD.match(para_body)
        if not lead:
            continue
        for m in _MARK.finditer(lead.group(1)):
            token = m.group(1)
            level = _level(token, path)
            while path and path[-1][0] >= level:
                path.pop()
            parent = path[-1][1] if path else root
            ref = f"{parent}({token})"
            if ref in open_starts:  # repeated marker; keep the first occurrence
                continue
            open_starts[ref] = offset + m.start()
            parents[ref] = parent
            order.append(ref)
            path.append((level, ref))

    # Each subdivision ends where the next subdivision at the same or a higher level starts, and never runs into
    # the history note ("(Amended by Stats. ...)") at the end of the section.
    def level_of(ref: str) -> int:
        return ref.count("(")

    body_end = len(text)
    note = _HISTORY_NOTE.search(text)
    if note is not None:
        body_end = note.start()

    for i, ref in enumerate(order):
        end = body_end
        for nxt in order[i + 1 :]:
            if level_of(nxt) <= level_of(ref):
                end = open_starts[nxt]
                break
        s = open_starts[ref]
        out.append(Section(ref, parents[ref], None, s, _trim_end(text, s, end)))
    return out


def _trim_end(text: str, start: int, end: int) -> int:
    while end > start and text[end - 1] in " \n":
        end -= 1
    return end


def split_federal(text: str) -> list[Section]:
    """CFR sections ('§ 463.4 Prohibited ...') when present; otherwise the whole document as one section."""
    out = [Section("document", None, None, 0, len(text))]
    starts: list[tuple[int, str, str]] = []
    for start, end in _paragraph_spans(text):
        m = _CFR.match(text[start:end])
        if m:
            starts.append((start, f"§ {m.group(1)}", m.group(2)[:200]))
    for i, (s, ref, heading) in enumerate(starts):
        e = starts[i + 1][0] if i + 1 < len(starts) else len(text)
        if any(x.ref == ref for x in out):
            continue
        out.append(Section(ref, "document", heading, s, _trim_end(text, s, e)))
    return out


_POLICY_HEADING = re.compile(r"^## §(\d+)\. (.+)$", re.MULTILINE)


def split_policy(text: str) -> list[Section]:
    """The internal policy (Markdown): each "## §N. Heading" starts section N, which runs to the next heading.
    Section refs are "§N", the form cards cite (like "§1784.42(a)" for the code)."""
    heads = list(_POLICY_HEADING.finditer(text))
    out = []
    for i, m in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        body_start = m.end()
        while body_start < end and text[body_start] in (" ", chr(10)):
            body_start += 1
        out.append(
            Section(f"§{m.group(1)}", None, m.group(2).strip(), body_start, _trim_end(text, body_start, end))
        )
    return out
