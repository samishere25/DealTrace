import importlib.util
import stat
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "make_secrets.py"


def _load(tmp: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location("make_secrets", SCRIPT)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    (tmp / ".env.example").write_text((SCRIPT.parent.parent / ".env.example").read_text())
    mod.EXAMPLE = tmp / ".env.example"
    mod.ENV = tmp / ".env"
    return mod


def _env(path: Path) -> dict[str, str]:
    out = {}
    for line in path.read_text().splitlines():
        if line and not line.startswith("#") and "=" in line:
            k, _, v = line.partition("=")
            out[k] = v
    return out


def test_fills_generated_values_and_never_keys(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    mod = _load(tmp_path)
    assert mod.main() == 0
    env = _env(tmp_path / ".env")
    for key in (
        "JWT_SECRET",
        "INGEST_API_KEY",
        "S3_ACCESS_KEY",
        "S3_SECRET_KEY",
        "DEMO_PASSWORD",
        "POSTGRES_PASSWORD",
        "DEALTRACE_APP_PASSWORD",
        "DATABASE_URL",
        "DATABASE_URL_OWNER",
    ):
        assert env[key], key
    assert env["MISTRAL_API_KEY"] == ""
    assert env["OPENSTATES_API_KEY"] == ""
    assert (
        env["DATABASE_URL"]
        == f"postgresql+psycopg://dealtrace_app:{env['DEALTRACE_APP_PASSWORD']}@postgres:5432/dealtrace"
    )
    assert stat.S_IMODE((tmp_path / ".env").stat().st_mode) == 0o600
    printed = capsys.readouterr().out
    assert env["JWT_SECRET"] not in printed


def test_second_run_keeps_values_and_user_keys(tmp_path: Path) -> None:
    mod = _load(tmp_path)
    mod.main()
    env_path = tmp_path / ".env"
    text = env_path.read_text().replace("MISTRAL_API_KEY=\n", "MISTRAL_API_KEY=user-added\n")
    env_path.write_text(text)
    first = _env(env_path)
    mod.main()
    second = _env(env_path)
    assert first == second
    assert second["MISTRAL_API_KEY"] == "user-added"
