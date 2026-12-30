"""Document text extraction and chunking.

Deliberately minimal for a 1 GiB node: pypdf (PDF), python-docx (DOCX) and
plain-text readers for txt/md/csv. Each parser streams from bytes in memory.
"""

from __future__ import annotations

import io
from collections.abc import Callable
from pathlib import Path

from .config import settings


def extract_pdf(data: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    pages = []
    for page in reader.pages:
        pages.append(page.extract_text() or "")
    return "\n\n".join(pages).strip()


def extract_docx(data: bytes) -> str:
    from docx import Document

    document = Document(io.BytesIO(data))
    return "\n".join(p.text for p in document.paragraphs if p.text).strip()


def extract_plain(data: bytes) -> str:
    return data.decode("utf-8", errors="replace").strip()


PARSERS: dict[str, Callable[[bytes], str]] = {
    ".pdf": extract_pdf,
    ".docx": extract_docx,
    ".txt": extract_plain,
    ".md": extract_plain,
    ".csv": extract_plain,
}


def parser_for(filename: str) -> Callable[[bytes], str] | None:
    return PARSERS.get(Path(filename).suffix.lower())


def extract_text(filename: str, data: bytes) -> str:
    parser = parser_for(filename)
    if parser is None:
        raise ValueError(f"no parser available for {filename}")
    return parser(data)


def chunk_text(text: str, target_words: int | None = None, overlap_words: int | None = None) -> list[str]:
    """Split text into overlapping word windows.

    Word-based windows approximate ~500-word / ~700-token chunks, which work
    well with text-embedding-3-small and leave plenty of context headroom.
    """
    target = settings.chunk_target_words if target_words is None else target_words
    overlap = settings.chunk_overlap_words if overlap_words is None else overlap_words
    words = text.split()
    if not words:
        return []
    if len(words) <= target:
        return [" ".join(words)]
    step = max(target - overlap, 1)
    chunks = []
    i = 0
    while i < len(words):
        chunks.append(" ".join(words[i:i + target]))
        if i + target >= len(words):
            break
        i += step
    return chunks
