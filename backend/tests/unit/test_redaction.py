import json

import pytest
import structlog

from app.core.otel import REDACTED, configure_logging, is_sensitive_key, redact


@pytest.mark.parametrize(
    "key",
    [
        "Authorization",
        "cookie",
        "Set-Cookie",
        "X-API-Key",
        "MISTRAL_API_KEY",
        "OPENSTATES_API_KEY",
        "JWT_SECRET",
        "s3_secret_key",
        "ingest_api_key",
        "password",
    ],
)
def test_sensitive_keys(key: str) -> None:
    assert is_sensitive_key(key)


@pytest.mark.parametrize("key", ["deal_number", "monthly_payment", "keyboard", "status"])
def test_ordinary_keys(key: str) -> None:
    assert not is_sensitive_key(key)


def test_redact_nested_values_and_url_passwords() -> None:
    data = {
        "headers": {"authorization": "Bearer abc", "accept": "json"},
        "items": [{"MISTRAL_API_KEY": "sk-123"}, "plain"],
        "url": "postgresql+psycopg://dealtrace_app:s3cr3t@postgres:5432/dealtrace",
    }
    out = redact(data)
    assert out["headers"] == {"authorization": REDACTED, "accept": "json"}
    assert out["items"][0] == {"MISTRAL_API_KEY": REDACTED}
    assert out["url"] == f"postgresql+psycopg://dealtrace_app:{REDACTED}@postgres:5432/dealtrace"
    assert data["headers"]["authorization"] == "Bearer abc"  # input untouched


def test_log_lines_never_contain_secrets(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging()
    structlog.reset_defaults()
    configure_logging()
    structlog.get_logger("t").info("calling", x_api_key="dt_ingest_secret", jwt_secret="zzz", deal="DT-10482")
    line = capsys.readouterr().out.strip().splitlines()[-1]
    record = json.loads(line)
    assert record["x_api_key"] == REDACTED
    assert record["jwt_secret"] == REDACTED
    assert record["deal"] == "DT-10482"
    assert "dt_ingest_secret" not in line and "zzz" not in line
