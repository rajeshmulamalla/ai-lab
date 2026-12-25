"""Agentic document ingestion.

Agent mode: an LLM tool-calling loop drives the pipeline — it decides the
parser and chunking strategy through tool calls (extract_text → plan_chunks
→ embed_and_store). If the agent fails or stalls, the deterministic path
takes over, so ingestion never hard-fails because of the LLM.
"""

from __future__ import annotations

import logging

from . import parsers, providers, s3
from .agents import Tool, run_agent_loop
from .config import settings
from .store import get_store

logger = logging.getLogger("rag.ingest")


class _IngestContext:
    def __init__(self, doc_id: str, s3_key: str, filename: str):
        self.doc_id = doc_id
        self.s3_key = s3_key
        self.filename = filename
        self.data: bytes | None = None
        self.text: str | None = None
        self.chunks: list[str] = []
        self.stored_count = 0


INGEST_SYSTEM_PROMPT = """You are a document ingestion agent for a RAG knowledge base.
Ingest the given document by calling the available tools, in this order:
1. extract_text — download the file from S3 and extract its plain text.
2. plan_chunks — split the text into overlapping chunks (defaults work well).
3. embed_and_store — embed the chunks and store them in the vector database.
After embed_and_store succeeds, stop calling tools and reply with a one-line
JSON summary like {"stored": 3}. Never output the document text itself."""


def _extract_tool(ctx: _IngestContext) -> Tool:
    def extract_text(parser: str = "auto") -> dict:
        if ctx.data is None:
            ctx.data = s3.download_bytes(ctx.s3_key)
        parser_fn = parsers.parser_for(ctx.filename)
        if parser_fn is None:
            return {"error": f"no parser available for {ctx.filename}; unsupported file type"}
        ctx.text = parser_fn(ctx.data)
        return {"chars": len(ctx.text), "filename": ctx.filename, "preview": ctx.text[:300]}

    return Tool(
        name="extract_text",
        description="Download the document from S3 and extract its plain text. Returns the character count and a short preview.",
        parameters={
            "type": "object",
            "properties": {
                "parser": {"type": "string", "enum": ["auto"], "description": "Parser selection; always use auto."}
            },
            "required": [],
        },
        fn=extract_text,
    )


def _plan_chunks_tool(ctx: _IngestContext) -> Tool:
    def plan_chunks(target_words: int | None = None, overlap_words: int | None = None) -> dict:
        if ctx.text is None:
            return {"error": "extract_text must run first"}
        tw = int(target_words or settings.chunk_target_words)
        ow = int(overlap_words or settings.chunk_overlap_words)
        ctx.chunks = parsers.chunk_text(ctx.text, tw, ow)
        return {"chunk_count": len(ctx.chunks), "target_words": tw, "overlap_words": ow}

    return Tool(
        name="plan_chunks",
        description="Split the extracted text into overlapping chunks for embedding.",
        parameters={
            "type": "object",
            "properties": {
                "target_words": {"type": "integer", "description": "Words per chunk (default 500)."},
                "overlap_words": {"type": "integer", "description": "Overlap between chunks in words (default 75)."},
            },
            "required": [],
        },
        fn=plan_chunks,
    )


def _embed_store_tool(ctx: _IngestContext, provider) -> Tool:
    def embed_and_store() -> dict:
        if not ctx.chunks:
            return {"error": "plan_chunks must run first"}
        if not (ctx.text or "").strip():
            return {"error": "document contained no extractable text"}
        store = get_store()
        store.delete_document_chunks(ctx.doc_id)  # reingest-safe: replace old chunks
        embeddings = provider.embed(ctx.chunks)
        ctx.stored_count = store.upsert_chunks(ctx.doc_id, ctx.s3_key, ctx.filename, ctx.chunks, embeddings)
        return {"stored": ctx.stored_count}

    return Tool(
        name="embed_and_store",
        description="Embed the planned chunks and upsert them into the vector store.",
        parameters={"type": "object", "properties": {}, "required": []},
        fn=embed_and_store,
    )


def _deterministic_ingest(ctx: _IngestContext, provider) -> None:
    if ctx.data is None:
        ctx.data = s3.download_bytes(ctx.s3_key)
    parser_fn = parsers.parser_for(ctx.filename)
    if parser_fn is None:
        raise ValueError(f"no parser available for {ctx.filename}")
    ctx.text = parser_fn(ctx.data)
    ctx.chunks = parsers.chunk_text(ctx.text)
    store = get_store()
    store.delete_document_chunks(ctx.doc_id)
    embeddings = provider.embed(ctx.chunks)
    ctx.stored_count = store.upsert_chunks(ctx.doc_id, ctx.s3_key, ctx.filename, ctx.chunks, embeddings)


def ingest_document(doc_id: str, s3_key: str, filename: str, mode: str | None = None) -> dict:
    """Ingest one document; returns {doc_id, status, chunks} or {doc_id, status, error}."""
    store = get_store()
    store.set_status(doc_id, "processing")
    mode = mode or settings.ingest_mode
    ctx = _IngestContext(doc_id, s3_key, filename)
    provider = providers.get_provider()
    try:
        if mode == "agent" and settings.llm_enabled:
            tools = [_extract_tool(ctx), _plan_chunks_tool(ctx), _embed_store_tool(ctx, provider)]
            user_msg = f"Ingest document: doc_id={doc_id}, filename={filename}, s3_key={s3_key}"
            result = run_agent_loop(provider, INGEST_SYSTEM_PROMPT, user_msg, tools)
            if ctx.stored_count == 0:
                logger.info(
                    "ingest agent stored nothing (%s); falling back to deterministic path",
                    (result.content or "no final message")[:100],
                )
                _deterministic_ingest(ctx, provider)
        else:
            _deterministic_ingest(ctx, provider)
        store.set_status(doc_id, "ready", error=None, chunk_count=ctx.stored_count)
        logger.info("ingested %s (%s): %d chunks", doc_id, filename, ctx.stored_count)
        return {"doc_id": doc_id, "status": "ready", "chunks": ctx.stored_count}
    except Exception as exc:
        logger.exception("ingestion failed for %s", doc_id)
        store.set_status(doc_id, "failed", error=str(exc))
        return {"doc_id": doc_id, "status": "failed", "error": str(exc)}
