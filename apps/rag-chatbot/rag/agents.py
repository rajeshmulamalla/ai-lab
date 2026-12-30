"""Minimal agent runtime: a tool-calling loop over an OpenAI-compatible API.

No framework dependency on purpose — this must fit comfortably on a
1 GiB single-node cluster. ~100 lines instead of LangGraph.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any, Callable

from .config import settings
from .providers import LLMProvider

logger = logging.getLogger("rag.agents")


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict  # JSON schema object
    fn: Callable[..., Any]

    @property
    def schema(self) -> dict:
        return {"name": self.name, "description": self.description, "parameters": self.parameters}


@dataclass
class AgentResult:
    content: str
    tool_trace: list = field(default_factory=list)  # [{name, arguments, result}]
    finished: bool = True

    @property
    def tool_call_count(self) -> int:
        return len(self.tool_trace)


def run_agent_loop(provider: LLMProvider, system_prompt: str, user_message: str, tools: list[Tool],
                   max_iterations: int | None = None) -> AgentResult:
    """Run a chat-completions loop until the model stops calling tools.

    The model decides which tools to call and when to stop; every call is
    logged (cost/debug visibility) and traced.
    """
    max_iterations = settings.max_iterations if max_iterations is None else max_iterations
    registry = {t.name: t for t in tools}
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_message},
    ]
    trace: list[dict] = []

    for _ in range(max_iterations):
        result = provider.chat(messages, tools=[t.schema for t in tools])
        if not result.tool_calls:
            return AgentResult(content=result.content or "", tool_trace=trace, finished=True)

        messages.append({
            "role": "assistant",
            "content": result.content,
            "tool_calls": [
                {
                    "id": tc["id"],
                    "type": "function",
                    "function": {"name": tc["name"], "arguments": json.dumps(tc["arguments"], default=str)},
                }
                for tc in result.tool_calls
            ],
        })
        for tc in result.tool_calls:
            tool = registry.get(tc["name"])
            args = tc["arguments"]
            if tool is None:
                payload = {"error": f"unknown tool: {tc['name']}"}
            elif not isinstance(args, dict):
                payload = {"error": f"invalid arguments for {tc['name']}: expected object"}
            elif "__invalid_json__" in args:
                payload = {"error": f"malformed JSON arguments for {tc['name']}: {args['__invalid_json__']}"}
            else:
                try:
                    payload = tool.fn(**args)
                except Exception as exc:  # tool errors go back to the model
                    payload = {"error": str(exc)}
            logger.info("tool call %s(%s) -> %s", tc["name"], args, str(payload)[:200])
            trace.append({"name": tc["name"], "arguments": args, "result": payload})
            messages.append({"role": "tool", "tool_call_id": tc["id"], "content": json.dumps(payload, default=str)})

    logger.warning("agent hit the iteration cap (%d)", max_iterations)
    return AgentResult(content="", tool_trace=trace, finished=False)
