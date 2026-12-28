"""S3 helpers for the documents bucket (uploads, downloads, listing)."""

from __future__ import annotations

import logging
from functools import lru_cache
from urllib.parse import unquote_plus

import boto3

from .config import settings

logger = logging.getLogger("rag.s3")


@lru_cache(maxsize=1)
def _client():
    return boto3.client("s3", region_name=settings.aws_region)


def upload_bytes(doc_id: str, filename: str, data: bytes) -> str:
    """Store an uploaded file under raw/<doc_id>/<filename> and return the key.

    The ObjectCreated event on this prefix triggers ingestion via SQS.
    """
    key = f"{settings.raw_prefix}{doc_id}/{filename}"
    _client().put_object(Bucket=settings.documents_bucket, Key=key, Body=data)
    return key


def download_bytes(s3_key: str) -> bytes:
    key = unquote_plus(s3_key)
    obj = _client().get_object(Bucket=settings.documents_bucket, Key=key)
    return obj["Body"].read()


def list_raw_objects() -> list[str]:
    """List all object keys under the raw/ prefix (used for re-ingestion/rescan)."""
    keys: list[str] = []
    paginator = _client().get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=settings.documents_bucket, Prefix=settings.raw_prefix):
        keys.extend(item["Key"] for item in page.get("Contents", []))
    return keys
