import io

import pytest

from rag import parsers


def test_chunk_text_sizes_and_overlap():
    text = " ".join(f"w{i}" for i in range(1000))
    chunks = parsers.chunk_text(text, target_words=100, overlap_words=20)
    assert len(chunks) > 1
    assert all(len(c.split()) <= 100 for c in chunks)
    first = chunks[0].split()
    second = chunks[1].split()
    assert first[-20:] == second[:20]  # overlap carried over


def test_chunk_text_zero_overlap():
    text = " ".join(f"w{i}" for i in range(10))
    chunks = parsers.chunk_text(text, target_words=5, overlap_words=0)
    assert chunks == ["w0 w1 w2 w3 w4", "w5 w6 w7 w8 w9"]


def test_chunk_text_empty():
    assert parsers.chunk_text("") == []


def test_chunk_text_short_text_single_chunk():
    assert parsers.chunk_text("one two three") == ["one two three"]


def test_extract_plain_utf8():
    assert parsers.extract_text("a.txt", "héllo".encode("utf-8")) == "héllo"


def test_extract_text_rejects_unknown_type():
    with pytest.raises(ValueError):
        parsers.extract_text("a.exe", b"x")


def test_docx_roundtrip():
    from docx import Document

    buf = io.BytesIO()
    doc = Document()
    doc.add_paragraph("hello rag world")
    doc.save(buf)
    text = parsers.extract_text("a.docx", buf.getvalue())
    assert "hello rag world" in text


def test_parser_for_lookup():
    assert parsers.parser_for("x.PDF") is parsers.extract_pdf
    assert parsers.parser_for("x.docx") is parsers.extract_docx
    assert parsers.parser_for("x.csv") is parsers.extract_plain
    assert parsers.parser_for("x.exe") is None
