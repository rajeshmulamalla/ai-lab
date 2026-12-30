"""OpenAI-compatible chat + embedding clients.

Any provider exposing an OpenAI-compatible API works by pointing
OPENAI_BASE_URL at it (OpenAI, Groq, Gemini-compat, local Ollama, ...).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Protocol

from openai import OpenAI

from .config import settings


@dataclass
class ChatResult:
    content: str | None
    tool_calls: list = field(default_factory=list)  # [{id, name, arguments}]


class LLMProvider(Protocol):
    def chat(self, messages: list, tools: list | None = None, model: str | None = None) -> ChatResult: ...
    def embed(self, texts: list[str]) -> list[list[float]]: ...


class OpenAIProvider:
    def __init__(self, api_key: str, base_url: str, chat_model: str, embed_model: str):
        self._client = OpenAI(api_key=api_key, base_url=base_url or "https://api.openai.com/v1")
        self.chat_model = chat_model
        self.embed_model = embed_model

    def chat(self, messages: list, tools: list | None = None, model: str | None = None) -> ChatResult:
        kwargs = {
            "model": model or self.chat_model,
            "messages": messages,
            "temperature": settings.temperature,
        }
        if tools:
            kwargs["tools"] = [{"type": "function", "function": t} for t in tools]
            kwargs["tool_choice"] = "auto"
        response = self._client.chat.completions.create(**kwargs)
        message = response.choices[0].message
        tool_calls = []
        for tc in message.tool_calls or []:
            raw_args = tc.function.arguments or "{}"
            try:
                args = json.loads(raw_args)
            except json.JSONDecodeError:
                args = {"__invalid_json__": raw_args}
            tool_calls.append({
                "id": tc.id,
                "name": tc.function.name,
                "arguments": args,
            })
        return ChatResult(content=message.content, tool_calls=tool_calls)

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        vectors: list[list[float]] = []
        for start in range(0, len(texts), settings.embed_batch_size):
            batch = texts[start:start + settings.embed_batch_size]
            response = self._client.embeddings.create(model=self.embed_model, input=batch)
            items = sorted(response.data, key=lambda item: getattr(item, "index", 0))
            vectors.extend(item.embedding for item in items)
        return vectors


_provider = None


def get_provider() -> OpenAIProvider:
    global _provider
    if _provider is None:
        _provider = OpenAIProvider(
            api_key=settings.openai_api_key,
            base_url=settings.openai_base_url,
            chat_model=settings.rag_model,
            embed_model=settings.embed_model,
        )
    return _provider


def set_provider(provider) -> None:
    """Swap the provider (used by tests; could also be used for runtime re-config)."""
    global _provider
    _provider = provider
