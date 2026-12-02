"""The API and worker image must carry every directory the code reads at runtime (prompts/ was missing once and the
drafter failed in the worker with FileNotFoundError)."""

from __future__ import annotations

import re
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]


def test_dockerfile_copies_every_runtime_directory() -> None:
    copied = set(
        re.findall(r"^COPY (\S+) \./", (BACKEND / "Dockerfile").read_text(encoding="utf-8"), flags=re.M)
    )
    used = set()
    for path in (BACKEND / "app").rglob("*.py"):
        used |= set(re.findall(r'parents\[2\] / "([a-z_]+)"', path.read_text(encoding="utf-8")))
    assert used, "expected the code to read some top-level directories"
    assert used <= copied, f"not copied into the image: {sorted(used - copied)}"
