import asyncio
import hmac
import json
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, File, Header, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware

from rag import s3, worker
from rag.config import ALLOWED_EXTENSIONS, settings
from rag.ingest_agent import ingest_document
from rag.query_agent import answer_question
from rag.store import get_store, new_doc_id

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("ai-lab")


def _validate_secret(expected: str, provided: str | None) -> None:
    """Raise 401 unless the expected webhook secret is set and matches."""
    if not expected or not provided:
        raise HTTPException(status_code=401, detail="Invalid webhook secret")
    if not hmac.compare_digest(expected, provided):
        raise HTTPException(status_code=401, detail="Invalid webhook secret")


def _validate_any_secret(provided: str | None) -> bool:
    for secret in (settings.chatbot_webhook_secret, settings.teams_webhook_secret):
        if secret and provided and hmac.compare_digest(secret, provided):
            return True
    return False


def _require_api_secret(x_webhook_secret: str | None = Header(default=None)) -> None:
    if not _validate_any_secret(x_webhook_secret):
        raise HTTPException(status_code=401, detail="Invalid webhook secret")


def _extract_question(body) -> str | None:
    if isinstance(body, dict):
        text = body.get("text") or body.get("question")
        if isinstance(text, str) and text.strip():
            return text.strip()
    return None


async def _parse_json_body(request: Request):
    try:
        return await request.json()
    except (json.JSONDecodeError, ValueError):
        raise HTTPException(status_code=400, detail="invalid JSON body")


async def _safe_ingest(doc_id: str, s3_key: str, filename: str) -> None:
    try:
        result = await asyncio.to_thread(ingest_document, doc_id, s3_key, filename)
        logger.info("ingestion finished: %s", result)
    except Exception:
        logger.exception("ingestion task failed for %s", doc_id)


def _schedule_ingest(app: FastAPI, doc_id: str, s3_key: str, filename: str) -> None:
    tasks: set[asyncio.Task] = getattr(app.state, "ingest_tasks", set())
    app.state.ingest_tasks = tasks
    task = asyncio.create_task(_safe_ingest(doc_id, s3_key, filename))
    tasks.add(task)
    task.add_done_callback(tasks.discard)


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.ingest_tasks = set()
    worker_task = None
    if settings.sqs_queue_url:
        logger.info("starting SQS ingestion worker (queue=%s)", settings.sqs_queue_url)
        worker_task = asyncio.create_task(worker.run_worker_loop())
    else:
        logger.info("SQS queue not configured; uploads are processed in-process")

    # Patchless Mitigation Platform, Phase 1: enroll this workload with the
    # control plane when explicitly enabled (local compose lab). The AWS
    # deployment never sets AI_LAB_GUARD, so this stays inert there.
    guard = None
    if os.getenv("AI_LAB_GUARD"):
        try:
            from ai_lab_guard import install as install_guard

            guard = install_guard(app)
            if guard is not None:
                # Apps with a lifespan do NOT run add_event_handler("startup")
                # callbacks — start the guard explicitly here (in a worker
                # thread so the enrollment calls don't block the event loop).
                await asyncio.to_thread(guard.start)
        except Exception:
            logger.exception("ai_lab_guard unavailable; continuing without it")

    yield

    if guard:
        await asyncio.to_thread(guard.stop)
    if worker_task:
        worker_task.cancel()
        await asyncio.gather(worker_task, return_exceptions=True)
    pending = list(app.state.ingest_tasks)
    if pending:
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)


app = FastAPI(title="ai-lab request receiver", lifespan=lifespan)

_cors_origins = [o.strip() for o in settings.cors_origins.split(",") if o.strip()]
if _cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type", "X-Webhook-Secret"],
    )


@app.get("/healthz")
async def healthz():
    return {"status": "ok"}


async def _handle_chat(source_secret: str, source: str, request: Request, x_webhook_secret: str | None):
    _validate_secret(source_secret, x_webhook_secret)
    body = await _parse_json_body(request)
    question = _extract_question(body)
    if question:
        if not settings.llm_enabled:
            return {"received": True, "source": source, "note": "RAG is disabled (OPENAI_API_KEY not set)"}
        rag = await asyncio.to_thread(answer_question, question)
        return {"received": True, "source": source, "answer": rag["answer"], "citations": rag["citations"]}
    return {"received": True, "source": source, "payload": body}


@app.post("/webhook/chatbot")
async def chatbot_webhook(request: Request, x_webhook_secret: str = Header(default=None)):
    return await _handle_chat(settings.chatbot_webhook_secret, "chatbot", request, x_webhook_secret)


@app.post("/webhook/teams")
async def teams_webhook(request: Request, x_webhook_secret: str = Header(default=None)):
    return await _handle_chat(settings.teams_webhook_secret, "teams", request, x_webhook_secret)


@app.post("/ask", dependencies=[Depends(_require_api_secret)])
async def ask(request: Request):
    if not settings.llm_enabled:
        raise HTTPException(status_code=503, detail="RAG is disabled (OPENAI_API_KEY not set)")
    body = await _parse_json_body(request)
    question = _extract_question(body)
    if not question:
        raise HTTPException(status_code=400, detail="body must contain a non-empty 'question' or 'text' field")
    rag = await asyncio.to_thread(answer_question, question)
    return {"answer": rag["answer"], "citations": rag["citations"]}


@app.post("/files/upload", dependencies=[Depends(_require_api_secret)])
async def upload_file(file: UploadFile = File(...)):
    if not settings.documents_bucket:
        raise HTTPException(status_code=503, detail="S3 documents bucket not configured")
    filename = Path(file.filename or "upload").name
    if Path(filename).suffix.lower() not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=400, detail=f"file type not allowed; allowed: {sorted(ALLOWED_EXTENSIONS)}")
    limit = settings.max_upload_mb * 1024 * 1024
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(status_code=413, detail=f"file exceeds the {settings.max_upload_mb} MB limit")
    doc_id = new_doc_id()
    s3_key = await asyncio.to_thread(s3.upload_bytes, doc_id, filename, data)
    get_store().create_document(doc_id, s3_key, filename, status="queued")
    if not settings.sqs_queue_url:
        # No event queue (local dev): process in-process instead.
        _schedule_ingest(app, doc_id, s3_key, filename)
    return {"document_id": doc_id, "s3_key": s3_key, "status": "queued"}


@app.get("/documents", dependencies=[Depends(_require_api_secret)])
async def list_documents():
    return {"documents": get_store().list_documents()}


@app.get("/documents/{doc_id}", dependencies=[Depends(_require_api_secret)])
async def get_document(doc_id: str):
    doc = get_store().get_document(doc_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="document not found")
    return doc


@app.post("/documents/{doc_id}/reingest", dependencies=[Depends(_require_api_secret)])
async def reingest_document(doc_id: str):
    if not settings.llm_enabled:
        raise HTTPException(status_code=503, detail="RAG is disabled (OPENAI_API_KEY not set)")
    doc = get_store().get_document(doc_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="document not found")
    get_store().set_status(doc_id, "queued", error=None)
    _schedule_ingest(app, doc_id, doc["s3_key"], doc["filename"])
    return {"document_id": doc_id, "status": "queued"}


@app.post("/documents/rescan", dependencies=[Depends(_require_api_secret)])
async def rescan_documents():
    """Re-ingest everything under raw/ — recovery path if the node/PVC was replaced."""
    if not settings.documents_bucket or not settings.llm_enabled:
        raise HTTPException(status_code=503, detail="RAG/S3 is not configured")
    keys = await asyncio.to_thread(s3.list_raw_objects)
    store = get_store()
    enqueued = 0
    for key in keys:
        filename = key.rsplit("/", 1)[-1]
        doc_id, created = store.get_or_create_document(key, filename, status="queued")
        if not created:
            store.set_status(doc_id, "queued", error=None)
        _schedule_ingest(app, doc_id, key, filename)
        enqueued += 1
    return {"enqueued": enqueued}
