import hashlib


def _vec(text: str) -> list[float]:
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    return [b / 255.0 for b in digest[:8]]


def test_registry_lifecycle(tmp_path):
    from rag.store import Store

    store = Store(tmp_path)
    store.create_document("d1", "raw/d1/a.txt", "a.txt", status="queued")
    assert store.get_document("d1")["status"] == "queued"
    assert store.get_document_by_key("raw/d1/a.txt")["doc_id"] == "d1"

    store.set_status("d1", "ready", chunk_count=5)
    doc = store.get_document("d1")
    assert doc["status"] == "ready"
    assert doc["chunk_count"] == 5

    store.set_status("d1", "failed", error="boom")
    assert store.get_document("d1")["error"] == "boom"

    assert len(store.list_documents()) == 1
    assert store.get_document("missing") is None


def test_chroma_upsert_search_delete(tmp_path):
    from rag.store import Store

    store = Store(tmp_path)
    texts = ["the battery lasts ten hours", "the warranty covers two years"]
    store.upsert_chunks("d1", "raw/d1/manual.txt", "manual.txt", texts, [_vec(t) for t in texts])

    assert store.document_chunk_ids("d1") == ["d1::chunk_0", "d1::chunk_1"]

    hits = store.search(_vec("the battery lasts ten hours"), top_k=1)
    assert hits[0]["id"] == "d1::chunk_0"
    assert hits[0]["metadata"]["filename"] == "manual.txt"
    assert hits[0]["metadata"]["chunk_index"] == 0
    assert "battery" in hits[0]["text"]

    assert store.delete_document_chunks("d1") == 2
    assert store.document_chunk_ids("d1") == []


def test_upsert_is_idempotent_on_reingest(tmp_path):
    from rag.store import Store

    store = Store(tmp_path)
    texts = ["alpha", "beta"]
    store.upsert_chunks("d1", "raw/d1/a.txt", "a.txt", texts, [_vec(t) for t in texts])
    # Reingest: new chunk set replaces the old one (delete + upsert).
    store.delete_document_chunks("d1")
    new_texts = ["gamma"]
    store.upsert_chunks("d1", "raw/d1/a.txt", "a.txt", new_texts, [_vec(t) for t in new_texts])
    assert store.document_chunk_ids("d1") == ["d1::chunk_0"]
