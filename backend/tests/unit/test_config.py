import pytest

from app.core.config import Settings


def _settings(**env: str) -> Settings:
    return Settings(_env_file=None, **env)  # type: ignore[call-arg]


def test_defaults_are_safe_without_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("GEMINI_API_KEY", "GEMINI_CHAT_MODEL", "GEMINI_EMBED_MODEL", "REGWATCH_MODE"):
        monkeypatch.delenv(name, raising=False)
    s = _settings()
    assert s.regwatch_mode == "replay"
    assert s.llm_cache_mode == "off"
    assert (s.gemini_chat_model, s.gemini_embed_model) == ("gemini-2.5-flash", "gemini-embedding-001")
    assert s.gemini_api_key is None


def test_gemini_settings_come_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_CHAT_MODEL", "gemini-2.5-pro")
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-real")
    s = _settings()
    assert s.gemini_chat_model == "gemini-2.5-pro"
    assert s.gemini_api_key is not None and "test-key-not-real" not in repr(s)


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
