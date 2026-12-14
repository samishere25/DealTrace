"""When in the recording each statement was said.

A segment is {start, end, char_start}: seconds from the start of the recording, and where its words begin in the
stored transcript. Audio gets them from Whisper's timed segments; a pasted transcript gets them from [mm:ss] or
[h:mm:ss] stamps at the start of its lines. A claim's time is the start of the segment its quote begins in.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

# A bracketed stamp at the start of a line or after a short speaker label ("[02:15]", "Jordan (1:02:15):"), or a bare
# one opening the line ("02:15 -"). A time inside a sentence ("the payment is 4:15") is not a stamp.
_LABEL = r"(?:[A-Za-z][\w'&/-]*(?:[ \t]+[A-Za-z][\w'&/-]*){0,2}[ \t]*)?"
_BRACKETED = r"[\[(](?:(?P<h1>\d{1,2}):)?(?P<m1>\d{1,2}):(?P<s1>\d{2})(?:\.\d+)?[\])]"
_BARE = r"(?:(?P<h2>\d{1,2}):)?(?P<m2>\d{1,2}):(?P<s2>\d{2})(?:\.\d+)?(?=[ \t:\-\u2013])"
STAMP = re.compile(r"^[ \t]*(?:" + _LABEL + _BRACKETED + "|" + _BARE + ")", re.MULTILINE)


def _field(seg: Any, name: str) -> Any:
    return seg.get(name) if isinstance(seg, dict) else getattr(seg, name, None)


def whisper_segments(raw: Iterable[Any] | None, text: str) -> list[dict[str, float | int]] | None:
    """Whisper's segments placed in the transcript: each segment's words are looked for from where the last ended."""
    if not raw:
        return None
    out: list[dict[str, float | int]] = []
    cursor = 0
    for seg in raw:
        start, end, words = _field(seg, "start"), _field(seg, "end"), str(_field(seg, "text") or "").strip()
        if start is None:
            continue
        at = text.find(words, cursor) if words else -1
        char_start = at if at >= 0 else cursor
        cursor = char_start + len(words) if at >= 0 else cursor
        out.append({"start": round(float(start), 2), "end": round(float(end if end is not None else start), 2),
                    "char_start": char_start})  # fmt: skip
    return out or None


def stamped_segments(text: str) -> list[dict[str, float | int]] | None:
    """Segments from a pasted transcript's [mm:ss] stamps; None when fewer than two lines carry one."""
    found = []
    for m in STAMP.finditer(text):
        n = "1" if m.group("m1") is not None else "2"
        hours, minutes, seconds = int(m.group("h" + n) or 0), int(m.group("m" + n)), int(m.group("s" + n))
        if seconds >= 60:
            continue
        found.append({"start": float(hours * 3600 + minutes * 60 + seconds), "char_start": m.start()})
    if len(found) < 2:
        return None
    for here, nxt in zip(found, [*found[1:], None], strict=True):
        here["end"] = nxt["start"] if nxt else here["start"]
    return found


def time_at(segments: list[dict[str, Any]] | None, char_pos: int | None) -> float | None:
    """Seconds into the recording at this place in the transcript (None when there are no segments)."""
    if not segments or char_pos is None:
        return None
    best = None
    for seg in segments:
        if int(seg["char_start"]) <= char_pos:
            best = seg
        else:
            break
    return float(best["start"]) if best else float(segments[0]["start"])


def clock(seconds: float) -> str:
    """02:15, or 1:02:15 past an hour."""
    s = int(seconds)
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60:02d}:{s % 60:02d}"
