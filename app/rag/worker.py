"""SQS long-poll worker: consumes S3 ObjectCreated events and ingests documents.

Runs as an asyncio task inside the app pod (started by the FastAPI lifespan
when DOCUMENTS_QUEUE_URL is set). One message at a time keeps memory flat on
the 1 GiB node. Failures are not deleted, so SQS redelivers and eventually
dead-letters them (maxReceiveCount=3).
"""

from __future__ import annotations

import asyncio
import json
import logging
from urllib.parse import unquote_plus

import boto3

from .config import settings
from .ingest_agent import ingest_document
from .store import get_store, new_doc_id

logger = logging.getLogger("rag.worker")


def _sqs_client():
    return boto3.client("sqs", region_name=settings.aws_region)


def _process_s3_record(record: dict) -> bool:
    s3rec = record.get("s3", {})
    bucket = s3rec.get("bucket", {}).get("name", "")
    key = unquote_plus(s3rec.get("object", {}).get("key", ""))
    if not key:
        return True
    if bucket != settings.documents_bucket:
        logger.warning("ignoring event for foreign bucket %s", bucket)
        return True
    filename = key.rsplit("/", 1)[-1]
    store = get_store()
    doc = store.get_document_by_key(key)
    if doc is None:
        # File was placed in S3 directly (bypassing the app); register it now.
        doc_id = new_doc_id()
        store.create_document(doc_id, key, filename, status="processing")
    else:
        doc_id = doc["doc_id"]
    result = ingest_document(doc_id, key, filename)
    return result.get("status") == "ready"


def _poll_and_process() -> int:
    """One long-poll cycle. Returns the number of messages seen."""
    sqs = _sqs_client()
    response = sqs.receive_message(
        QueueUrl=settings.sqs_queue_url,
        MaxNumberOfMessages=1,
        WaitTimeSeconds=20,
    )
    messages = response.get("Messages", [])
    for msg in messages:
        try:
            body = json.loads(msg["Body"])
        except Exception:
            # Malformed messages can never succeed — drop them with a warning.
            logger.warning("dropping non-JSON SQS message %s", msg.get("MessageId"))
            sqs.delete_message(QueueUrl=settings.sqs_queue_url, ReceiptHandle=msg["ReceiptHandle"])
            continue
        ok = True
        for record in body.get("Records", []):
            ok = _process_s3_record(record) and ok
        if ok:
            sqs.delete_message(QueueUrl=settings.sqs_queue_url, ReceiptHandle=msg["ReceiptHandle"])
    return len(messages)


async def run_worker_loop() -> None:
    logger.info("SQS ingestion worker started (queue=%s)", settings.sqs_queue_url)
    while True:
        try:
            count = await asyncio.to_thread(_poll_and_process)
            if count:
                logger.info("processed %d SQS message(s)", count)
        except asyncio.CancelledError:
            logger.info("SQS ingestion worker stopped")
            raise
        except Exception:
            logger.exception("SQS poll cycle failed; retrying in 5s")
            await asyncio.sleep(5)
