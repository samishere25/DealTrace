"""Model registry backed by MinIO (spec 12.3). Artifacts are joblib files saved with their SHA-256; ml_models keeps one
active model per (name, product_type). Loading checks the hash."""

from __future__ import annotations

import hashlib
import io
from collections.abc import Callable
from functools import lru_cache
from typing import Any
from uuid import UUID

import joblib
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core import clock
from app.core.db import new_id
from app.ml.models import MlModel

Putter = Callable[[str, bytes, str], None]
Getter = Callable[[str], bytes]


def dump(obj: Any) -> tuple[bytes, str]:
    buf = io.BytesIO()
    joblib.dump(obj, buf)
    data = buf.getvalue()
    return data, hashlib.sha256(data).hexdigest()


def register(session: Session, put: Putter, *, name: str, product_type: str | None, obj: Any, features: list[str],
             params: dict[str, Any], metrics: dict[str, Any], data_label: str) -> MlModel:  # fmt: skip
    """Save the artifact, add the registry row and make it the active model for (name, product_type)."""
    same = (MlModel.name == name, MlModel.product_type.is_not_distinct_from(product_type))
    version = (session.execute(select(func.max(MlModel.version)).where(*same)).scalar() or 0) + 1
    data, sha = dump(obj)
    key = f"models/{name}/{product_type or 'all'}/v{version}-{sha[:12]}.joblib"
    put(key, data, "application/octet-stream")
    session.execute(update(MlModel).where(*same, MlModel.is_active.is_(True)).values(is_active=False))
    row = MlModel(id=new_id(), name=name, version=version, product_type=product_type, data_label=data_label,
                  feature_list=features, params=params, metrics=metrics, artifact_key=key, artifact_sha256=sha,
                  is_active=True, trained_at=clock.now())  # fmt: skip
    session.add(row)
    session.flush()
    return row


def load(get: Getter, key: str, sha: str) -> Any:
    data = get(key)
    if hashlib.sha256(data).hexdigest() != sha:
        raise ValueError(f"model artifact {key} does not match its recorded SHA-256")
    return joblib.load(io.BytesIO(data))


@lru_cache(maxsize=16)
def cached(model_id: UUID, key: str, sha: str) -> Any:
    from app.core.storage import docs_bucket, get_bytes

    return load(lambda k: get_bytes(docs_bucket(), k), key, sha)


def active(session: Session, name: str, product_type: str | None = None) -> MlModel | None:
    q = select(MlModel).where(MlModel.name == name, MlModel.product_type.is_not_distinct_from(product_type),
                              MlModel.is_active.is_(True))  # fmt: skip
    return session.execute(q).scalars().first()
