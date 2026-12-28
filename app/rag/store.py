"""Vector store (Chroma, embedded) + SQLite document registry."""

from __future__ import annotations

import sqlite3
import threading
import time
import uuid
from pathlib import Path

import chromadb

from .config import settings

COLLECTION_NAME = "documents"
UPSERT_BATCH = 64


def new_doc_id() -> str:
    return uuid.uuid4().hex[:12]


class Store:
    def __init__(self, data_dir: Path | str | None = None):
        self.data_dir = Path(data_dir or settings.data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(str(self.data_dir / "registry.db"), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute(
            """
            CREATE TABLE IF NOT EXISTS documents (
                doc_id TEXT PRIMARY KEY,
                s3_key TEXT,
                filename TEXT,
                status TEXT,
                error TEXT,
                chunk_count INTEGER DEFAULT 0,
                created_at REAL,
                updated_at REAL
            )
            """
        )
        self._db.commit()
        chroma_settings = chromadb.config.Settings(anonymized_telemetry=False)
        self._chroma = chromadb.PersistentClient(path=str(self.data_dir / "chroma"), settings=chroma_settings)
        self._col = self._chroma.get_or_create_collection(COLLECTION_NAME, metadata={"hnsw:space": "cosine"})

    # ------------------------------------------------------------------
    # SQLite registry
    # ------------------------------------------------------------------

    def create_document(self, doc_id: str, s3_key: str, filename: str, status: str = "queued") -> None:
        now = time.time()
        with self._lock:
            self._db.execute(
                "INSERT OR REPLACE INTO documents "
                "(doc_id, s3_key, filename, status, error, chunk_count, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, NULL, 0, ?, ?)",
                (doc_id, s3_key, filename, status, now, now),
            )
            self._db.commit()

    def get_document(self, doc_id: str) -> dict | None:
        with self._lock:
            row = self._db.execute("SELECT * FROM documents WHERE doc_id = ?", (doc_id,)).fetchone()
        return dict(row) if row is not None else None

    def get_document_by_key(self, s3_key: str) -> dict | None:
        with self._lock:
            row = self._db.execute("SELECT * FROM documents WHERE s3_key = ?", (s3_key,)).fetchone()
        return dict(row) if row is not None else None

    def get_or_create_document(self, s3_key: str, filename: str | None = None,
                               status: str = "queued") -> tuple[str, bool]:
        """Return (doc_id, created) for an S3 key, creating the registry row if absent."""
        existing = self.get_document_by_key(s3_key)
        if existing is not None:
            return existing["doc_id"], False
        doc_id = new_doc_id()
        resolved_name = filename or s3_key.rsplit("/", 1)[-1]
        self.create_document(doc_id, s3_key, resolved_name, status=status)
        return doc_id, True

    def list_documents(self) -> list[dict]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM documents ORDER BY created_at DESC").fetchall()
        return [dict(r) for r in rows]

    def set_status(self, doc_id: str, status: str, error: str | None = None, chunk_count: int | None = None) -> None:
        now = time.time()
        with self._lock:
            if chunk_count is not None:
                self._db.execute(
                    "UPDATE documents SET status=?, error=?, chunk_count=?, updated_at=? WHERE doc_id=?",
                    (status, error, chunk_count, now, doc_id),
                )
            else:
                self._db.execute(
                    "UPDATE documents SET status=?, error=?, updated_at=? WHERE doc_id=?",
                    (status, error, now, doc_id),
                )
            self._db.commit()

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # ------------------------------------------------------------------
    # Chroma vector collection
    # ------------------------------------------------------------------

    def upsert_chunks(self, doc_id: str, s3_key: str, filename: str,
                      texts: list[str], embeddings: list[list[float]]) -> int:
        ids = [f"{doc_id}::chunk_{i}" for i in range(len(texts))]
        metadatas = [
            {"doc_id": doc_id, "s3_key": s3_key, "filename": filename, "chunk_index": i}
            for i in range(len(texts))
        ]
        for start in range(0, len(ids), UPSERT_BATCH):
            end = start + UPSERT_BATCH
            self._col.upsert(
                ids=ids[start:end],
                embeddings=embeddings[start:end],
                documents=texts[start:end],
                metadatas=metadatas[start:end],
            )
        return len(ids)

    def delete_document_chunks(self, doc_id: str) -> int:
        ids = self.document_chunk_ids(doc_id)
        if ids:
            self._col.delete(ids=ids)
        return len(ids)

    def document_chunk_ids(self, doc_id: str) -> list[str]:
        return self._col.get(where={"doc_id": doc_id})["ids"]

    def search(self, query_embedding: list[float], top_k: int = 5) -> list[dict]:
        result = self._col.query(
            query_embeddings=[query_embedding],
            n_results=max(1, top_k),
            include=["documents", "metadatas", "distances"],
        )
        hits = []
        for i, chunk_id in enumerate(result["ids"][0]):
            hits.append({
                "id": chunk_id,
                "text": result["documents"][0][i],
                "metadata": result["metadatas"][0][i],
                "distance": result["distances"][0][i],
            })
        return hits


_store: Store | None = None


def get_store() -> Store:
    global _store
    if _store is None:
        _store = Store()
    return _store


def reset_store(data_dir: Path | str | None = None) -> None:
    """Force a fresh store (tests). Passing data_dir installs one immediately."""
    global _store
    if _store is not None:
        _store.close()
    _store = Store(data_dir) if data_dir is not None else None
