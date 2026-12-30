import main
from fastapi.testclient import TestClient
from rag.config import settings
from rag.store import get_store

client = TestClient(main.app)

AUTH = {"X-Webhook-Secret": "chatbot-secret"}


def test_ask_returns_answer_and_citations(monkeypatch):
    monkeypatch.setattr(main, "answer_question", lambda q: {
        "answer": "42",
        "citations": [{"filename": "a.txt", "s3_key": "raw/x/a.txt", "chunk_index": 0, "score": 0.1}],
    })
    r = client.post("/ask", json={"question": "meaning?"}, headers=AUTH)
    assert r.status_code == 200
    data = r.json()
    assert data["answer"] == "42"
    assert data["citations"][0]["filename"] == "a.txt"


def test_ask_requires_a_question():
    r = client.post("/ask", json={"foo": "bar"}, headers=AUTH)
    assert r.status_code == 400


def test_ask_rejects_invalid_json():
    r = client.post("/ask", content=b"{not json", headers={**AUTH, "Content-Type": "application/json"})
    assert r.status_code == 400


def test_ask_rejects_bad_secret():
    r = client.post("/ask", json={"question": "hi"}, headers={"X-Webhook-Secret": "nope"})
    assert r.status_code == 401


def test_ask_503_when_rag_disabled(monkeypatch):
    monkeypatch.setattr(settings, "openai_api_key", "")
    r = client.post("/ask", json={"question": "hi"}, headers=AUTH)
    assert r.status_code == 503


def test_upload_rejects_disallowed_type():
    r = client.post(
        "/files/upload",
        files={"file": ("evil.exe", b"boom", "application/octet-stream")},
        headers=AUTH,
    )
    assert r.status_code == 400


def test_upload_rejects_bad_secret():
    r = client.post(
        "/files/upload",
        files={"file": ("a.txt", b"hi", "text/plain")},
        headers={"X-Webhook-Secret": "nope"},
    )
    assert r.status_code == 401


def test_upload_registers_document(monkeypatch, fake_provider):
    fake_provider()
    monkeypatch.setattr(main.s3, "upload_bytes", lambda doc_id, name, data: f"raw/{doc_id}/{name}")
    # Queue configured: upload only registers; the SQS event would trigger ingestion.
    monkeypatch.setattr(settings, "sqs_queue_url", "https://sqs.us-east-1.amazonaws.com/1/ai-lab-doc-events")
    r = client.post("/files/upload", files={"file": ("notes.txt", b"hello world", "text/plain")}, headers=AUTH)
    assert r.status_code == 200
    data = r.json()
    assert data["status"] == "queued"
    assert data["s3_key"].endswith("notes.txt")

    docs = client.get("/documents", headers=AUTH).json()["documents"]
    assert docs[0]["doc_id"] == data["document_id"]
    assert docs[0]["status"] == "queued"

    detail = client.get(f"/documents/{data['document_id']}", headers=AUTH).json()
    assert detail["filename"] == "notes.txt"


def test_upload_503_without_bucket(monkeypatch):
    monkeypatch.setattr(settings, "documents_bucket", "")
    r = client.post("/files/upload", files={"file": ("a.txt", b"hi", "text/plain")}, headers=AUTH)
    assert r.status_code == 503


def test_document_detail_404():
    r = client.get("/documents/missing", headers=AUTH)
    assert r.status_code == 404


def test_reingest(monkeypatch):
    async def fake_safe_ingest(doc_id, key, filename):
        pass

    monkeypatch.setattr(main, "_safe_ingest", fake_safe_ingest)
    get_store().create_document("doc123", "raw/doc123/a.txt", "a.txt", status="ready")
    r = client.post("/documents/doc123/reingest", headers=AUTH)
    assert r.status_code == 200
    assert r.json() == {"document_id": "doc123", "status": "queued"}
    assert client.post("/documents/missing/reingest", headers=AUTH).status_code == 404


def test_rescan_enqueues_everything_in_s3(monkeypatch, fake_provider):
    fake_provider()

    async def fake_safe_ingest(doc_id, key, filename):
        pass

    monkeypatch.setattr(main, "_safe_ingest", fake_safe_ingest)
    monkeypatch.setattr(main.s3, "list_raw_objects", lambda: ["raw/a/x.txt", "raw/b/y.txt"])
    r = client.post("/documents/rescan", headers=AUTH)
    assert r.status_code == 200
    assert r.json() == {"enqueued": 2}
    filenames = {d["filename"] for d in client.get("/documents", headers=AUTH).json()["documents"]}
    assert filenames == {"x.txt", "y.txt"}
