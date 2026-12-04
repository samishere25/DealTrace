"""Object storage (MinIO through the S3 API; AWS S3 is a configuration change)."""

from __future__ import annotations

from datetime import datetime
from functools import cache
from typing import Any

import boto3

from app.core.config import get_settings


@cache
def _client() -> Any:
    s = get_settings()
    return boto3.client(
        "s3",
        endpoint_url=s.s3_endpoint_url,
        aws_access_key_id=s.s3_access_key.get_secret_value(),
        aws_secret_access_key=s.s3_secret_key.get_secret_value(),
        region_name="us-east-1",
    )


def put_bytes(bucket: str, key: str, data: bytes, mime_type: str) -> None:
    _client().put_object(Bucket=bucket, Key=key, Body=data, ContentType=mime_type)


def get_bytes(bucket: str, key: str) -> bytes:
    body = _client().get_object(Bucket=bucket, Key=key)["Body"]
    return bytes(body.read())


def docs_bucket() -> str:
    return get_settings().s3_bucket_docs


# --- retained objects (evidence packs) ---------------------------------------------------------------------------------
# The evidence bucket is created with object lock, which also turns on versioning: a locked version cannot be deleted
# or overwritten before its retain-until date. A later PUT to the same key adds a new version on top (the tamper demo
# does exactly that); the locked original stays and can still be read by its version id.


def evidence_bucket() -> str:
    return get_settings().s3_bucket_evidence


def put_retained(bucket: str, key: str, data: bytes, mime_type: str, retain_until: datetime) -> str | None:
    """Store with a GOVERNANCE-mode retention date. Returns the object version id."""
    r = _client().put_object(
        Bucket=bucket, Key=key, Body=data, ContentType=mime_type, ObjectLockMode="GOVERNANCE",
        ObjectLockRetainUntilDate=retain_until,
    )  # fmt: skip
    version: str | None = r.get("VersionId")
    return version


def put_version(bucket: str, key: str, data: bytes, mime_type: str) -> str | None:
    """A new version on top of the key, with no retention (the tamper demo)."""
    version: str | None = (
        _client().put_object(Bucket=bucket, Key=key, Body=data, ContentType=mime_type).get("VersionId")
    )
    return version


def get_latest(bucket: str, key: str) -> tuple[bytes, str | None]:
    r = _client().get_object(Bucket=bucket, Key=key)
    return bytes(r["Body"].read()), r.get("VersionId")


def get_version(bucket: str, key: str, version_id: str | None) -> bytes:
    args: dict[str, str] = {"Bucket": bucket, "Key": key, **({"VersionId": version_id} if version_id else {})}
    return bytes(_client().get_object(**args)["Body"].read())


def retention(bucket: str, key: str, version_id: str | None) -> datetime | None:
    """The retain-until date of one version, or None when it has none."""
    args: dict[str, str] = {"Bucket": bucket, "Key": key, **({"VersionId": version_id} if version_id else {})}
    try:
        r = _client().get_object_retention(**args)
    except Exception:
        return None
    value = r.get("Retention", {}).get("RetainUntilDate")
    return value if isinstance(value, datetime) else None


def versions(bucket: str, key: str) -> list[str]:
    """Version ids of the key, newest first."""
    r = _client().list_object_versions(Bucket=bucket, Prefix=key)
    return [str(v["VersionId"]) for v in r.get("Versions", []) if v.get("Key") == key]


def delete_version(bucket: str, key: str, version_id: str) -> None:
    _client().delete_object(Bucket=bucket, Key=key, VersionId=version_id)
