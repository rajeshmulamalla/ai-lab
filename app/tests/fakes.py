"""Scripted, offline provider for tests (no network, deterministic embeddings)."""

import hashlib

from rag.providers import ChatResult


def _vec(text: str) -> list[float]:
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    return [b / 255.0 for b in digest[:8]]


class FakeProvider:
    def __init__(self, chat_script=None):
        # Each item: a string (final content) or a dict {name, arguments, id} (tool call).
        self.chat_script = list(chat_script or [])
        self.chat_calls = []
        self.embed_calls = []

    def chat(self, messages, tools=None, model=None):
        self.chat_calls.append({"messages": messages, "tools": tools})
        if not self.chat_script:
            return ChatResult(content="", tool_calls=[])
        step = self.chat_script.pop(0)
        if isinstance(step, str):
            return ChatResult(content=step, tool_calls=[])
        return ChatResult(
            content=None,
            tool_calls=[{
                "id": step.get("id", "call_1"),
                "name": step["name"],
                "arguments": step.get("arguments", {}),
            }],
        )

    def embed(self, texts):
        self.embed_calls.append(list(texts))
        return [_vec(t) for t in texts]
