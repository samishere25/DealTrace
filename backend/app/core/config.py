"""Application settings (spec section 4), read from the environment and backend/.env."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

APP_VERSION = "0.1.0"

DbRole = Literal["owner", "app", "assistant", "sim", "eval"]


class Settings(BaseSettings):
    """Every variable in backend/.env.example. Secrets are SecretStr so they never print."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: Literal["local", "test", "demo"] = "local"

    database_url: SecretStr = SecretStr("")
    database_url_owner: SecretStr = SecretStr("")
    database_url_assistant: SecretStr = SecretStr("")
    database_url_sim: SecretStr = SecretStr("")
    database_url_eval: SecretStr = SecretStr("")

    redis_url: str = "redis://localhost:6379/0"

    s3_endpoint_url: str = "http://localhost:9000"
    s3_access_key: SecretStr = SecretStr("")
    s3_secret_key: SecretStr = SecretStr("")
    s3_bucket_docs: str = "dealtrace-docs"
    s3_bucket_models: str = "dealtrace-models"
    # Evidence packs: a bucket created with object lock (minio-init), so each pack keeps a retention date.
    s3_bucket_evidence: str = "dealtrace-evidence"
    evidence_retention_years: int = 2

    jwt_secret: SecretStr = SecretStr("")
    jwt_access_ttl_min: int = 15
    jwt_refresh_ttl_days: int = 7

    # Login protection (spec 13.5)
    login_rate_limit_per_minute: int = 5
    login_lockout_failures: int = 10
    login_lockout_minutes: int = 15

    # Groq: chat for rule drafting, threshold rationales and the review assistant. Groq has no embeddings API, so
    # law sections are not embedded; law search and watchlist relevance use keyword matching.
    groq_api_key: SecretStr | None = None
    # More Groq keys (other accounts): when one key hits its rate limit, requests move to the next one.
    groq_api_key_2: SecretStr | None = None
    groq_api_key_3: SecretStr | None = None
    groq_chat_model: str = "openai/gpt-oss-120b"
    # Speech to text for the F&I conversation checker.
    groq_transcribe_model: str = "whisper-large-v3-turbo"
    openstates_api_key: SecretStr | None = None

    ingest_api_key: SecretStr = SecretStr("")
    # Where the simulator posts events (it uses the ingestion API like a real DMS).
    api_base_url: str = "http://localhost:8000"
    demo_password: SecretStr = SecretStr("")
    # One-click sign-in as a seeded demo user from the login page (app/auth/demo.py). Turn off on any deployment
    # that other people can reach.
    demo_quick_login: bool = True

    regwatch_mode: Literal["live", "replay"] = "replay"
    llm_cache_mode: Literal["off", "read", "readwrite"] = "off"

    otel_exporter_otlp_endpoint: str = ""
    otel_service_name: str = "dealtrace-api"

    cors_origins: str = "http://localhost:5173"
    # Where a phone on the same Wi-Fi reaches the web app (http://<this computer's LAN IP>:5173). The customer QR code
    # links to {public_base_url}/t/{token}.
    public_base_url: str = "http://localhost:5173"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    def database_url_for(self, role: DbRole) -> str:
        """Connection URL for one database role. The app role uses DATABASE_URL."""
        by_role: dict[DbRole, SecretStr] = {
            "owner": self.database_url_owner,
            "app": self.database_url,
            "assistant": self.database_url_assistant,
            "sim": self.database_url_sim,
            "eval": self.database_url_eval,
        }
        url = by_role[role].get_secret_value()
        if not url:
            env = "DATABASE_URL" if role == "app" else f"DATABASE_URL_{role.upper()}"
            raise RuntimeError(f"{env} is not set. Run `make secrets` to create backend/.env.")
        return url


@lru_cache
def get_settings() -> Settings:
    return Settings()
