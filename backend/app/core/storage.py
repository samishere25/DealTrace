"""Object storage (MinIO through the S3 API; AWS S3 is a configuration change)."""

from __future__ import annotations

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
