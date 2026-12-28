"""Agentic RAG query: search tool + answer with citations."""

from __future__ import annotations

import logging

from . import providers
from .agents import Tool, run_agent_loop
from .config import settings
from .store import get_store

logger = logging.getLogger("rag.query")

MAX_TOP_K = 10
MAX_PASSAGE_CHARS = 1200

QUERY_SYSTEM_PROMPT = """You are a retrieval-augmented assistant answering questions about a knowledge base of documents.
Rules:
- Use the search_documents tool to find relevant passages before answering. If the first results are poor, call it again with a refined query.
- Answer ONLY from the retrieved passages. Cite the source file and chunk inline like [filename#chunk_index] (e.g. [report.docx#2]).
- If nothing relevant is found after searching, say plainly that the knowledge base does not contain the answer.
- Be concise (2-6 sentences)."""


def _build_citations(retrieved: list[dict]) -> list[dict]:
    """Build deduplicated structured citations for all retrieved chunks."""
    citations = []
    seen: set[str] = set()
    for hit in retrieved:
        if hit["id"] in seen:
            continue
        seen.add(hit["id"])
        citations.append({
            "filename": hit["metadata"]["filename"],
            "s3_key": hit["metadata"]["s3_key"],
            "chunk_index": hit["metadata"]["chunk_index"],
            "score": round(hit["distance"], 3),
        })
    return citations


def answer_question(question: str, top_k: int | None = None) -> dict:
    provider = providers.get_provider()
    store = get_store()
    default_k = settings.top_k if top_k is None else top_k
    retrieved: list[dict] = []

    def search_documents(query: str, top_k: int | None = None) -> dict:
        try:
            requested_k = default_k if top_k is None else int(top_k)
        except (TypeError, ValueError):
            requested_k = default_k
        k = max(1, min(requested_k, MAX_TOP_K))
        try:
            embedding = provider.embed([query])[0]
            hits = store.search(embedding, k)
        except Exception as exc:
            logger.exception("search_documents failed")
            return {"error": f"search failed: {exc}"}
        retrieved.extend(hits)
        if not hits:
            return {
                "results": [],
                "note": "no documents matched; refine the query, or state that the knowledge base has no answer.",
            }
        return {
            "results": [
                {
                    "filename": hit["metadata"]["filename"],
                    "s3_key": hit["metadata"]["s3_key"],
                    "chunk_index": hit["metadata"]["chunk_index"],
                    "distance": round(hit["distance"], 3),
                    "passage": hit["text"][:MAX_PASSAGE_CHARS],
                }
                for hit in hits
            ]
        }

    tool = Tool(
        name="search_documents",
        description="Semantic search over ingested document chunks. Returns the most relevant passages with their source file and chunk index.",
        parameters={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "The search query; may be a reformulation of the user's question."},
                "top_k": {"type": "integer", "minimum": 1, "maximum": MAX_TOP_K,
                          "description": f"How many passages to return (default {settings.top_k})."},
            },
            "required": ["query"],
        },
        fn=search_documents,
    )

    result = run_agent_loop(provider, QUERY_SYSTEM_PROMPT, question, [tool])
    return {
        "answer": result.content,
        "citations": _build_citations(retrieved),
        "tool_calls": [t["name"] for t in result.tool_trace],
    }
