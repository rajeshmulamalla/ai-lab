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
from .providers import LLMProvider
from .store import get_store

logger = logging.getLogger("rag.ingest")

MIN_CHUNK_WORDS = 50
MAX_CHUNK_WORDS = 2000


class _IngestContext:
    def __init__(self, doc_id: str, s3_key: str, filename: str):
        self.doc_id = doc_id
        self.s3_key = s3_key
        self.filename = filename
        self.data: bytes | None = None
        self.text: str | None = None
        self.chunks: list[str] = []
        self.stored_count = 0

    def extract(self) -> str:
        if self.data is None:
            self.data = s3.download_bytes(self.s3_key)
        self.text = parsers.extract_text(self.filename, self.data)
        return self.text

    def chunk(self, target_words: int | None = None, overlap_words: int | None = None) -> tuple[int, int]:
        if self.text is None:
            raise ValueError("extract_text must run first")
        raw_tw = settings.chunk_target_words if target_words is None else int(target_words)
        tw = max(MIN_CHUNK_WORDS, min(raw_tw, MAX_CHUNK_WORDS))
        raw_ow = settings.chunk_overlap_words if overlap_words is None else int(overlap_words)
        ow = max(0, min(raw_ow, tw - 1))
        self.chunks = parsers.chunk_text(self.text, tw, ow)
        return tw, ow

    def embed_and_store(self, provider: LLMProvider) -> int:
        if not (self.text or "").strip():
            raise ValueError("document contained no extractable text")
        if not self.chunks:
            raise ValueError("plan_chunks must run first")
        # Compute embeddings BEFORE deleting old chunks so failed calls keep prior data.
        embeddings = provider.embed(self.chunks)
        store = get_store()
        store.delete_document_chunks(self.doc_id)  # reingest-safe: replace old chunks
        self.stored_count = store.upsert_chunks(self.doc_id, self.s3_key, self.filename, self.chunks, embeddings)
        return self.stored_count


INGEST_SYSTEM_PROMPT = """You are a document ingestion agent for a RAG knowledge base.
Ingest the given document by calling the available tools, in this order:
1. extract_text — download the file from S3 and extract its plain text.
2. plan_chunks — split the text into overlapping chunks (defaults work well).
3. embed_and_store — embed the chunks and store them in the vector database.
After embed_and_store succeeds, stop calling tools and reply with a one-line
JSON summary like {"stored": 3}. Never output the document text itself."""


def _extract_tool(ctx: _IngestContext) -> Tool:
    def extract_text(parser: str = "auto") -> dict:
        try:
            text = ctx.extract()
        except ValueError as exc:
            return {"error": str(exc)}
        return {"chars": len(text), "filename": ctx.filename, "preview": text[:300]}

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
        try:
            tw, ow = ctx.chunk(target_words, overlap_words)
        except ValueError as exc:
            return {"error": str(exc)}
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


def _embed_store_tool(ctx: _IngestContext, provider: LLMProvider) -> Tool:
    def embed_and_store() -> dict:
        try:
            stored = ctx.embed_and_store(provider)
        except ValueError as exc:
            return {"error": str(exc)}
        return {"stored": stored}

    return Tool(
        name="embed_and_store",
        description="Embed the planned chunks and upsert them into the vector store.",
        parameters={"type": "object", "properties": {}, "required": []},
        fn=embed_and_store,
    )


def _deterministic_ingest(ctx: _IngestContext, provider: LLMProvider) -> None:
    if ctx.text is None:
        ctx.extract()
    if not ctx.chunks:
        ctx.chunk()
    ctx.embed_and_store(provider)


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
