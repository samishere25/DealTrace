"""`make secrets`: create backend/.env from .env.example and fill missing generated values.

Only empty values are filled; existing values are kept. GROQ_API_KEY and OPENSTATES_API_KEY are never
touched. Values are never printed, only the names of the variables that were filled. Standard library only.
"""

from __future__ import annotations

import os
import secrets
import stat
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
EXAMPLE = BACKEND / ".env.example"
ENV = BACKEND / ".env"

NEVER_TOUCH = {"GROQ_API_KEY", "GROQ_API_KEY_2", "GROQ_API_KEY_3", "OPENSTATES_API_KEY"}
ROLES = {
    "OWNER": "dealtrace_owner",
    "APP": "dealtrace_app",
    "ASSISTANT": "dealtrace_assistant",
    "SIM": "dealtrace_sim",
    "EVAL": "dealtrace_eval",
}


def _token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def _password() -> str:
    # URL-safe alphabet only, so the value can sit inside a connection URL unescaped.
    return secrets.token_hex(24)


GENERATORS = {
    "POSTGRES_PASSWORD": _password,
    **{f"DEALTRACE_{k}_PASSWORD": _password for k in ROLES},
    "S3_ACCESS_KEY": lambda: "dealtrace-" + secrets.token_hex(6),
    "S3_SECRET_KEY": _password,
    "JWT_SECRET": lambda: _token(48),
    "INGEST_API_KEY": lambda: "dt_ingest_" + _token(32),
    "DEMO_PASSWORD": lambda: secrets.token_hex(8),
}


def _parse(lines: list[str]) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key, _, value = stripped.partition("=")
            values[key.strip()] = value.strip()
    return values


def main() -> int:
    if not EXAMPLE.exists():
        print(f"missing {EXAMPLE}", file=sys.stderr)
        return 1
    created = not ENV.exists()
    lines = (ENV if ENV.exists() else EXAMPLE).read_text(encoding="utf-8").splitlines()
    current = _parse(lines)

    # Variables added to .env.example after .env was created are appended.
    example_values = _parse(EXAMPLE.read_text(encoding="utf-8").splitlines())
    for key, value in example_values.items():
        if key not in current:
            lines.append(f"{key}={value}")
            current[key] = value

    filled: list[str] = []
    for key, gen in GENERATORS.items():
        if not current.get(key):
            current[key] = gen()
            filled.append(key)

    db = current.get("POSTGRES_DB") or "dealtrace"
    for suffix, role in ROLES.items():
        key = "DATABASE_URL" if suffix == "APP" else f"DATABASE_URL_{suffix}"
        if not current.get(key):
            pw = current[f"DEALTRACE_{suffix}_PASSWORD"]
            current[key] = f"postgresql+psycopg://{role}:{pw}@postgres:5432/{db}"
            filled.append(key)

    out: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key = stripped.partition("=")[0].strip()
            if key in NEVER_TOUCH:
                out.append(line)
                continue
            out.append(f"{key}={current[key]}")
        else:
            out.append(line)

    ENV.write_text("\n".join(out) + "\n", encoding="utf-8", newline="\n")  # LF on Windows too (env_file)
    os.chmod(ENV, stat.S_IRUSR | stat.S_IWUSR)
    action = "created" if created else "updated"
    print(f"backend/.env {action}; filled: {', '.join(filled) if filled else 'nothing (all values present)'}")
    missing = [k for k in sorted(NEVER_TOUCH) if not current.get(k)]
    if missing:
        print(f"not set (add them yourself in backend/.env when a phase needs them): {', '.join(missing)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
