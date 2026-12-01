import pytest

from app.core.config import Settings


def _settings(**env: str) -> Settings:
    return Settings(_env_file=None, **env)  # type: ignore[call-arg]


def test_defaults_are_safe_without_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("MISTRAL_MODEL", "MISTRAL_CHAT_MODEL", "REGWATCH_MODE"):
        monkeypatch.delenv(name, raising=False)
    s = _settings()
    assert s.regwatch_mode == "replay"
    assert s.llm_cache_mode == "off"
    assert s.mistral_chat_model == "mistral-small-latest"
    assert s.mistral_api_key is None


def test_prototype_mistral_model_is_a_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MISTRAL_CHAT_MODEL", raising=False)
    monkeypatch.setenv("MISTRAL_MODEL", "mistral-medium-latest")
    assert _settings().mistral_chat_model == "mistral-medium-latest"
    monkeypatch.setenv("MISTRAL_CHAT_MODEL", "mistral-small-latest")
    assert _settings().mistral_chat_model == "mistral-small-latest"


def test_secrets_do_not_print(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JWT_SECRET", "very-secret-value")
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://dealtrace_app:pw123@postgres:5432/dealtrace")
    s = _settings()
    assert "very-secret-value" not in repr(s)
    assert "pw123" not in repr(s)
    assert s.database_url_for("app").endswith("@postgres:5432/dealtrace")


def test_missing_role_url_explains_how_to_fix(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL_EVAL", raising=False)
    with pytest.raises(RuntimeError, match="make secrets"):
        _settings().database_url_for("eval")


def test_cors_origins_split() -> None:
    s = _settings(cors_origins="http://localhost:5173, http://127.0.0.1:5173")
    assert s.cors_origin_list == ["http://localhost:5173", "http://127.0.0.1:5173"]
