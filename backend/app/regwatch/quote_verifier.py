"""Exact quote verification with offsets (spec 11.4).

1. Both texts are normalised: NFKC, curly quotes and dashes to ASCII, whitespace runs to one space, with a map from
   every normalised character back to its original offset.
2. A quote needs at least 8 words, or must be the complete text of its subdivision (short items such as
   section 1784.42(a)(5)). A quote that still holds a <<PASTE ...>> placeholder always fails.
3. Found in the section text -> verified, with original offsets. Not found -> mismatch.

A verified quote proves the text exists, not that it was understood; human approval stays mandatory.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Literal

VERIFIER_VERSION = "quote-verifier-1"
MIN_WORDS = 8
PLACEHOLDER = "<<PASTE"
# Curly single quotes and prime -> ', curly double quotes and double prime -> ", hyphens, dashes and minus -> -.
_SINGLE = (0x2018, 0x2019, 0x201A, 0x201B, 0x2032)
_DOUBLE = (0x201C, 0x201D, 0x201E, 0x201F, 0x2033)
_DASHES = (0x2010, 0x2011, 0x2012, 0x2013, 0x2014, 0x2015, 0x2212)
_ASCII = str.maketrans({**dict.fromkeys(map(chr, _SINGLE), "'"), **dict.fromkeys(map(chr, _DOUBLE), '"'),
                        **dict.fromkeys(map(chr, _DASHES), "-")})  # fmt: skip
_MARKER_BEFORE = re.compile(r"(?:^|\s)\([0-9A-Za-z]{1,5}\)\s?$")
_AFTER_OK = re.compile(r"^[;.,:]?(?:\s(?:or|and))?\s*(?:\(|$)")


@dataclass(frozen=True)
class Normalised:
    text: str
    index: list[int]  # index[i] = offset in the original text of normalised character i


def normalise(original: str) -> Normalised:
    out: list[str] = []
    index: list[int] = []
    pending_space = False
    for i, ch in enumerate(original):
        for c in unicodedata.normalize("NFKC", ch).translate(_ASCII):
            if c.isspace():
                pending_space = bool(out)
                continue
            if pending_space:
                out.append(" ")
                index.append(i)
                pending_space = False
            out.append(c)
            index.append(i)
    return Normalised("".join(out), index)


@dataclass(frozen=True)
class QuoteCheck:
    verification: Literal["verified", "mismatch"]
    reason: str
    char_start: int | None = None
    char_end: int | None = None


def word_count(text: str) -> int:
    return len(normalise(text).text.split())


def _complete_subdivision(section: str, start: int, end: int) -> bool:
    return bool(_MARKER_BEFORE.search(section[:start])) and bool(_AFTER_OK.match(section[end:]))


def verify(quote: str, section_text: str | None) -> QuoteCheck:
    """section_text is None when section_ref does not exist in the cited document version."""
    if PLACEHOLDER in quote:
        return QuoteCheck("mismatch", "quote is still a <<PASTE>> placeholder")
    if section_text is None:
        return QuoteCheck("mismatch", "section_ref not found in the document version")
    q = normalise(quote).text.strip(" ")
    if not q:
        return QuoteCheck("mismatch", "empty quote")
    sec = normalise(section_text)
    at = sec.text.find(q)
    if at < 0:
        return QuoteCheck("mismatch", "quote not found in the section text")
    end = at + len(q)
    if len(q.split()) < MIN_WORDS and not _complete_subdivision(sec.text, at, end):
        return QuoteCheck(
            "mismatch", f"quote has fewer than {MIN_WORDS} words and is not a complete subdivision"
        )
    return QuoteCheck("verified", "exact match", sec.index[at], sec.index[end - 1] + 1)
