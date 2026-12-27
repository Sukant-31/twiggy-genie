"""Streaming chat with tool calls against any OpenAI-compatible API.

Providers are tried in order. If one is rate limited or down, the next takes over.
"""
import asyncio
import json
import logging
import re
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

import httpx2 as httpx

from .config import settings

log = logging.getLogger("twiggy.llm")

# Any value Google documents as "no signature available", needed when history came from another provider.
SKIP_SIGNATURE = {"google": {"thought_signature": "skip_thought_signature_validator"}}


@dataclass(frozen=True)
class Provider:
    name: str
    base_url: str
    api_key: str
    model: str
    usd_per_m_input: float  # list price, used for the cost figure in the evals
    usd_per_m_output: float


def providers() -> list[Provider]:
    every = [
        Provider("gemini", "https://generativelanguage.googleapis.com/v1beta/openai", settings.gemini_api_key,
                 settings.gemini_model, 0.30, 2.50),
        Provider("groq", "https://api.groq.com/openai/v1", settings.groq_api_key, settings.groq_model, 0.33, 0.71),
        Provider("openrouter", "https://openrouter.ai/api/v1", settings.openrouter_api_key,
                 settings.openrouter_model, 0, 0),
    ]
    return [p for p in every if p.api_key and p.model]


class LLMUnavailable(Exception):
    pass


class RateLimited(LLMUnavailable):
    """A 429 that says how long to wait, e.g. Groq's free tier: "Please try again in 9.32s"."""

    def __init__(self, message: str, wait_seconds: float | None):
        super().__init__(message)
        self.wait_seconds = wait_seconds


MAX_RATE_LIMIT_WAIT = 30  # seconds. Groq's free tier often asks for 10-20 s; past 30, an error is kinder


def _wait_from(response, detail: str) -> float | None:
    if retry_after := response.headers.get("retry-after"):
        try:
            return float(retry_after)
        except ValueError:
            pass
    # Groq: "Please try again in 9.32s". Gemini: "retryDelay": "23s", deep in the error body.
    match = re.search(r"try again in ([0-9.]+)s", detail) or re.search(r'"retryDelay":\s*"([0-9.]+)s"', detail)
    return float(match.group(1)) if match else None


@dataclass
class Reply:
    text: str = ""
    tool_calls: list[dict] = field(default_factory=list)
    model: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0

    def as_message(self) -> dict:
        message: dict = {"role": "assistant", "content": self.text}
        if self.tool_calls:
            message["tool_calls"] = self.tool_calls
        return message


def _messages_for(provider: Provider, messages: list[dict]) -> list[dict]:
    """Gemini wants its thought signatures back on tool calls; other providers reject the extra field."""
    adapted = []
    for message in messages:
        if message.get("tool_calls"):
            calls = []
            for call in message["tool_calls"]:
                call = dict(call)
                extra = call.pop("extra_content", None)
                if provider.name == "gemini":
                    call["extra_content"] = extra or SKIP_SIGNATURE
                calls.append(call)
            message = {**message, "tool_calls": calls}
        adapted.append(message)
    return adapted


def _merge_tool_call(calls: list[dict], delta: dict) -> None:
    """Tool calls arrive in fragments. The first has the id and name, later ones add argument text."""
    index = delta.get("index")
    if index is None:  # some providers send whole calls without an index
        index = len(calls)
    while len(calls) <= index:
        calls.append({"id": "", "type": "function", "function": {"name": "", "arguments": ""}})
    call, function = calls[index], delta.get("function") or {}
    call["id"] = delta.get("id") or call["id"]
    call["function"]["name"] = function.get("name") or call["function"]["name"]
    call["function"]["arguments"] += function.get("arguments") or ""
    if delta.get("extra_content"):
        call["extra_content"] = delta["extra_content"]


async def _stream_one(provider: Provider, messages: list[dict], tools: list[dict]) -> AsyncIterator[str | Reply]:
    body = {
        "model": provider.model, "messages": _messages_for(provider, messages),
        "stream": True, "stream_options": {"include_usage": True}, "temperature": 0.2, "reasoning_effort": "low",
    }
    if tools:
        body["tools"] = tools
    reply = Reply(model=f"{provider.name}/{provider.model}")
    timeout = httpx.Timeout(60, connect=10)
    async with httpx.AsyncClient(timeout=timeout) as http:
        async with http.stream("POST", f"{provider.base_url}/chat/completions", json=body,
                               headers={"Authorization": f"Bearer {provider.api_key}"}) as response:
            if response.status_code != 200:
                detail = (await response.aread()).decode(errors="replace")
                message = f"{provider.name} returned {response.status_code}: {detail[:300]}"
                if response.status_code == 429:  # parse the whole body: Gemini puts the wait near the end
                    raise RateLimited(message, _wait_from(response, detail))
                raise LLMUnavailable(message)
            async for line in response.aiter_lines():
                if not line.startswith("data:") or line.strip() == "data: [DONE]":
                    continue
                chunk = json.loads(line[5:])
                if usage := chunk.get("usage"):  # running totals, so the last one wins
                    reply.input_tokens = usage.get("prompt_tokens", 0)
                    reply.output_tokens = usage.get("completion_tokens", 0)
                for choice in chunk.get("choices") or []:
                    delta = choice.get("delta") or {}
                    for call in delta.get("tool_calls") or []:
                        _merge_tool_call(reply.tool_calls, call)
                    if text := delta.get("content"):
                        reply.text += text
                        yield text
    for number, call in enumerate(reply.tool_calls):
        call["id"] = call["id"] or f"call_{len(messages)}_{number}"
    if not reply.text and not reply.tool_calls:
        raise LLMUnavailable(f"{provider.name} sent an empty reply")
    reply.cost_usd = (reply.input_tokens * provider.usd_per_m_input
                      + reply.output_tokens * provider.usd_per_m_output) / 1_000_000
    yield reply


async def stream_chat(messages: list[dict], tools: list[dict]) -> AsyncIterator[str | Reply]:
    """Yields pieces of text as they arrive, then one final Reply."""
    configured = providers()
    if not configured:
        raise LLMUnavailable("No model is configured. Set GEMINI_API_KEY, GROQ_API_KEY or OPENROUTER_API_KEY.")
    for provider in configured:
        for attempt in range(2):  # a second try only after a short, announced rate-limit wait
            started = False
            try:
                async for piece in _stream_one(provider, messages, tools):
                    started = True
                    yield piece
                return
            except (LLMUnavailable, httpx.HTTPError, json.JSONDecodeError) as error:
                log.warning("LLM call failed on %s: %s", provider.name, error)
                if started:  # text is already on the user's screen, so don't start over elsewhere
                    raise LLMUnavailable("The model stopped mid-answer") from error
                wait = getattr(error, "wait_seconds", None)
                if attempt == 0 and wait is not None and wait <= MAX_RATE_LIMIT_WAIT:
                    await asyncio.sleep(wait + 0.5)
                    continue
                break
    raise LLMUnavailable("Every configured model is busy or down")
