"""Test settings. Environment variables beat backend/.env in pydantic-settings, so tests never reach the
compose hostnames or export traces, whatever backend/.env contains."""

import os

os.environ["APP_ENV"] = "test"
os.environ["OTEL_EXPORTER_OTLP_ENDPOINT"] = ""
os.environ["REDIS_URL"] = "redis://127.0.0.1:6399/0"  # never contacted by unit tests
os.environ["CORS_ORIGINS"] = "http://localhost:5173"

from app.core.config import get_settings

get_settings.cache_clear()
