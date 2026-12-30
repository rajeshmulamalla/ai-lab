import hashlib

from rag import query_agent
from rag.store import get_store


def _vec(text: str) -> list[float]:
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    return [b / 255.0 for b in digest[:8]]


def _seed(store):
    texts = ["battery life is ten hours", "the warranty covers two years"]
    store.upsert_chunks("d1", "raw/d1/manual.txt", "manual.txt", texts, [_vec(t) for t in texts])


def test_answer_cites_retrieved_chunk(fake_provider):
    fake_provider([
        # Hash-based fake embeddings: an exact-text query guarantees the top hit.
        {"name": "search_documents", "arguments": {"query": "battery life is ten hours", "top_k": 2}},
        "Battery life is ten hours [manual.txt#0].",
    ])
    _seed(get_store())
    result = query_agent.answer_question("how long does the battery last?")
    assert "ten hours" in result["answer"]
    assert result["tool_calls"] == ["search_documents"]
    assert result["citations"][0]["filename"] == "manual.txt"
    assert result["citations"][0]["chunk_index"] == 0
    assert result["citations"][0]["s3_key"] == "raw/d1/manual.txt"


def test_agent_refines_query_with_second_search(fake_provider):
    fake_provider([
        {"name": "search_documents", "arguments": {"query": "battery", "top_k": 1}},
        {"name": "search_documents", "arguments": {"query": "battery duration hours", "top_k": 2}},
        "Ten hours [manual.txt#0].",
    ])
    _seed(get_store())
    result = query_agent.answer_question("battery?")
    assert result["tool_calls"] == ["search_documents", "search_documents"]
    assert len(result["citations"]) == 2  # deduped by chunk id


def test_exhausted_script_returns_empty_answer(fake_provider):
    fake_provider([{"name": "search_documents", "arguments": {"query": "x"}}])
    result = query_agent.answer_question("anything")
    assert result["answer"] == ""
    assert result["tool_calls"] == ["search_documents"]


def test_search_failure_returned_to_model(fake_provider):
    fake_provider([
        {"name": "search_documents", "arguments": {"query": "x"}},
        "I could not search the knowledge base.",
    ])
    # Empty knowledge base: search tool succeeds but returns no results.
    result = query_agent.answer_question("anything")
    assert result["answer"] == "I could not search the knowledge base."
    assert result["citations"] == []


def test_malformed_json_tool_arguments_handled(fake_provider):
    fake_provider([
        {"name": "search_documents", "arguments": {"__invalid_json__": "{bad json"}},
        "Sorry, let me stop here.",
    ])
    result = query_agent.answer_question("anything")
    assert result["answer"] == "Sorry, let me stop here."
    assert result["tool_calls"] == ["search_documents"]
