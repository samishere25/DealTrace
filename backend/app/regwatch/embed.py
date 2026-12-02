"""Section embeddings with mistral-embed, in batches of 32 (spec 11.2). Without MISTRAL_API_KEY sections are stored
without embeddings and `dealtrace regwatch embed` fills them later."""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Protocol

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.regwatch.models import EMBEDDING_DIM, DocumentSection

BATCH = 32
log = structlog.get_logger(__name__)

# Fixed topic list for watchlist relevance (spec 11.2).
TOPICS = (
    "add-on products sold with a vehicle, such as service contracts and theft protection",
    "guaranteed asset protection (GAP) waiver or insurance on a vehicle loan",
    "vehicle service contracts and extended warranties",
    "advertised price, total price and price disclosure for motor vehicles",
    "vehicle financing terms, annual percentage rate, term and monthly payment",
)
TOPIC_KEYWORDS = (
    "add-on", "service contract", "gap", "guaranteed asset protection", "warranty", "total price", "offering price",
    "advertis", "financing", "annual percentage rate", "apr", "monthly payment", "dealer", "motor vehicle",
)  # fmt: skip


class Embedder(Protocol):
    model: str

    def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


class MistralEmbedder:
    def __init__(self, api_key: str, model: str) -> None:
        from langchain_mistralai import MistralAIEmbeddings

        self.model = model
        self._client = MistralAIEmbeddings(model=model, api_key=api_key)  # type: ignore[call-arg]

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), BATCH):
            out.extend(self._client.embed_documents(list(texts[i : i + BATCH])))
        for v in out:
            if len(v) != EMBEDDING_DIM:
                raise ValueError(f"expected {EMBEDDING_DIM}-dimensional embeddings, got {len(v)}")
        return out


def embedder_from(settings: Settings) -> Embedder | None:
    key = settings.mistral_api_key.get_secret_value() if settings.mistral_api_key else ""
    if not key:
        log.warning(
            "embeddings_skipped", reason="MISTRAL_API_KEY is not set; run `dealtrace regwatch embed` later"
        )
        return None
    return MistralEmbedder(key, settings.mistral_embed_model)


def embed_sections(session: Session, embedder: Embedder, sections: Sequence[DocumentSection]) -> int:
    todo = [s for s in sections if s.embedding is None]
    if not todo:
        return 0
    vectors = embedder.embed([s.text for s in todo])
    for s, v in zip(todo, vectors, strict=True):
        s.embedding = v
        s.embedding_model = embedder.model
    session.flush()
    return len(todo)


def embed_missing(session: Session, embedder: Embedder, limit: int = 2000) -> int:
    rows = list(
        session.execute(
            select(DocumentSection).where(DocumentSection.embedding.is_(None)).limit(limit)
        ).scalars()
    )
    return embed_sections(session, embedder, rows)


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def keyword_relevance(text: str) -> float:
    """Fallback without embeddings: share of topic keywords present, 0 to 1."""
    t = text.lower()
    hits = sum(1 for k in TOPIC_KEYWORDS if k in t)
    return round(min(1.0, hits / 5), 4)


def relevance(text: str, embedder: Embedder | None) -> tuple[float, str]:
    if embedder is None:
        return keyword_relevance(text), "keyword match (no embeddings yet)"
    try:
        doc, *topics = embedder.embed([text[:8000], *TOPICS])
    except Exception as exc:  # the provider refused or failed: score by keywords instead
        log.warning("relevance_embedding_failed", error=f"{type(exc).__name__}: {exc}"[:300])
        return keyword_relevance(text), "keyword match (embedding service unavailable)"
    scores = [cosine(doc, t) for t in topics]
    best = max(range(len(scores)), key=lambda i: scores[i])
    return round(max(0.0, scores[best]), 4), f"closest topic: {TOPICS[best]}"
