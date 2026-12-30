import pytest

from rag import ingest_agent
from rag.store import get_store

WORDS = " ".join(f"word{i}" for i in range(1200))  # 3 chunks at 500/75 defaults


def test_deterministic_ingest(monkeypatch, fake_provider):
    provider = fake_provider()
    monkeypatch.setattr(ingest_agent.s3, "download_bytes", lambda key: WORDS.encode())
    store = get_store()
    store.create_document("d1", "raw/d1/notes.txt", "notes.txt", status="queued")

    result = ingest_agent.ingest_document("d1", "raw/d1/notes.txt", "notes.txt", mode="deterministic")

    assert result["status"] == "ready"
    assert result["chunks"] == 3
    assert provider.embed_calls  # embeddings actually produced
    doc = store.get_document("d1")
    assert doc["status"] == "ready"
    assert doc["chunk_count"] == 3
    assert len(store.document_chunk_ids("d1")) == 3


def test_agent_ingest_full_tool_chain(monkeypatch, fake_provider):
    fake_provider([
        {"name": "extract_text", "arguments": {"parser": "auto"}},
        {"name": "plan_chunks", "arguments": {}},
        {"name": "embed_and_store", "arguments": {}},
        '{"stored": 1}',
    ])
    monkeypatch.setattr(ingest_agent.s3, "download_bytes", lambda key: ("alpha beta " * 200).encode())
    store = get_store()
    store.create_document("d2", "raw/d2/notes.md", "notes.md", status="queued")

    result = ingest_agent.ingest_document("d2", "raw/d2/notes.md", "notes.md", mode="agent")

    assert result["status"] == "ready"
    assert result["chunks"] >= 1
    assert store.get_document("d2")["status"] == "ready"


def test_agent_falls_back_to_deterministic_when_it_stalls(monkeypatch, fake_provider):
    # Agent calls extract_text then stops calling tools without storing anything.
    fake_provider([
        {"name": "extract_text", "arguments": {"parser": "auto"}},
        "I could not finish.",
    ])
    monkeypatch.setattr(ingest_agent.s3, "download_bytes", lambda key: WORDS.encode())
    store = get_store()
    store.create_document("d3", "raw/d3/notes.txt", "notes.txt", status="queued")

    result = ingest_agent.ingest_document("d3", "raw/d3/notes.txt", "notes.txt", mode="agent")

    assert result["status"] == "ready"
    assert result["chunks"] == 3


def test_ingest_failure_marks_document_failed(monkeypatch, fake_provider):
    fake_provider()

    def boom(key):
        raise RuntimeError("S3 down")

    monkeypatch.setattr(ingest_agent.s3, "download_bytes", boom)
    store = get_store()
    store.create_document("d4", "raw/d4/x.txt", "x.txt", status="queued")

    result = ingest_agent.ingest_document("d4", "raw/d4/x.txt", "x.txt", mode="deterministic")

    assert result["status"] == "failed"
    assert "S3 down" in result["error"]
    assert store.get_document("d4")["status"] == "failed"


def test_ingest_unsupported_extension_fails_cleanly(monkeypatch, fake_provider):
    fake_provider()
    monkeypatch.setattr(ingest_agent.s3, "download_bytes", lambda key: b"data")
    store = get_store()
    store.create_document("d5", "raw/d5/x.exe", "x.exe", status="queued")

    result = ingest_agent.ingest_document("d5", "raw/d5/x.exe", "x.exe", mode="deterministic")

    assert result["status"] == "failed"
    assert "no parser" in result["error"]


def test_reingest_preserves_old_chunks_when_embed_fails(monkeypatch, fake_provider):
    provider = fake_provider()
    monkeypatch.setattr(ingest_agent.s3, "download_bytes", lambda key: b"hello world")
    store = get_store()
    store.create_document("d6", "raw/d6/notes.txt", "notes.txt", status="queued")

    first = ingest_agent.ingest_document("d6", "raw/d6/notes.txt", "notes.txt", mode="deterministic")
    assert first["status"] == "ready"
    old_ids = store.document_chunk_ids("d6")
    assert old_ids

    def boom(texts):
        raise RuntimeError("embed API down")

    provider.embed = boom
    second = ingest_agent.ingest_document("d6", "raw/d6/notes.txt", "notes.txt", mode="deterministic")
    assert second["status"] == "failed"
    assert store.document_chunk_ids("d6") == old_ids


def test_deterministic_ingest_rejects_empty_text(monkeypatch, fake_provider):
    fake_provider()
    monkeypatch.setattr(ingest_agent.s3, "download_bytes", lambda key: b"   \n\t  ")
    store = get_store()
    store.create_document("d7", "raw/d7/empty.txt", "empty.txt", status="queued")

    result = ingest_agent.ingest_document("d7", "raw/d7/empty.txt", "empty.txt", mode="deterministic")
    assert result["status"] == "failed"
    assert "no extractable text" in result["error"]
