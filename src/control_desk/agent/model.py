"""Talks to Sarvam's chat model. No other file knows how the API works.

Swapping the model means writing another class with the same chat method. The tests do this with a
scripted model that needs no key and no network.
"""

import os
import time
from dataclasses import dataclass, field
from typing import Protocol

import httpx

URL = "https://api.sarvam.ai/v2/chat/completions"
# Made for live dialogue. It never spends hidden "reasoning" tokens, so replies start sooner.
MODEL_NAME = "sarvam-105b-conversations"
# The same size of model, but it thinks before it answers. Too slow for a call, good for judging one.
THINKING_MODEL_NAME = "sarvam-105b"
MAX_REPLY_TOKENS = 400  # enough for a short reply or a tool call, and it caps a runaway reply
TIMEOUT_SECONDS = 20
TRIES = 2

# Rupees per million tokens, from Sarvam's price page on 23 December 2026, before GST.
PRICE_IN, PRICE_IN_CACHED, PRICE_OUT = 10, 0.25, 25


class ModelError(Exception):
    """The model could not give a usable answer."""


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: str  # JSON text written by the model, so it may be wrong


@dataclass(frozen=True)
class ModelReply:
    text: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    cut_off: bool = False
    tokens_in: int = 0
    tokens_cached: int = 0
    tokens_out: int = 0

    @property
    def rupees(self) -> float:
        fresh = self.tokens_in - self.tokens_cached
        total = fresh * PRICE_IN + self.tokens_cached * PRICE_IN_CACHED
        return (total + self.tokens_out * PRICE_OUT) / 1_000_000


class Model(Protocol):
    """What the loop needs from any model."""

    def chat(self, messages: list[dict], tools: list[dict], call_id: str) -> ModelReply: ...


class SarvamModel:
    def __init__(
        self,
        api_key: str | None = None,
        transport: httpx.BaseTransport | None = None,
        name: str = MODEL_NAME,
        max_tokens: int = MAX_REPLY_TOKENS,
        timeout: int = TIMEOUT_SECONDS,
    ):
        self.api_key = api_key or os.getenv("SARVAM_API_KEY")
        self.name, self.max_tokens, self.timeout = name, max_tokens, timeout
        self.transport = transport  # only the tests set this, to fake the network

    def chat(self, messages: list[dict], tools: list[dict], call_id: str) -> ModelReply:
        if not self.api_key:
            raise ModelError("SARVAM_API_KEY is not set")
        body = {
            "model": self.name,
            "messages": messages,
            "max_tokens": self.max_tokens,
        }
        if tools:
            body["tools"] = tools
        headers = {
            "api-subscription-key": self.api_key,
            # Keeps one conversation on one server, which can make later turns faster.
            "x-session-affinity": call_id,
        }
        problem = "no answer"
        for attempt in range(TRIES):
            if attempt:
                time.sleep(0.5)
            try:
                with httpx.Client(timeout=self.timeout, transport=self.transport) as client:
                    response = client.post(URL, json=body, headers=headers)
            except httpx.HTTPError as error:
                problem = type(error).__name__
                continue
            # Too many requests, or trouble on their side. Trying again may work.
            if response.status_code == 429 or response.status_code >= 500:
                problem = f"status {response.status_code}"
                continue
            # Any other error is our mistake, such as a bad key. Trying again would not help.
            if response.status_code != 200:
                raise ModelError(f"status {response.status_code}")
            return read_reply(response)
        raise ModelError(f"{problem}, after {TRIES} tries")


def read_reply(response: httpx.Response) -> ModelReply:
    """Turn the answer into a ModelReply. OpenAI answers in the same shape, so the evals use it too."""
    try:
        data = response.json()
        choice = data["choices"][0]
        message = choice["message"]
        usage = data.get("usage") or {}
        # This part of the reply is missing altogether when nothing was cached.
        cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
        return ModelReply(
            text=(message.get("content") or "").strip(),
            tool_calls=[
                ToolCall(call["id"], call["function"]["name"], call["function"]["arguments"])
                for call in message.get("tool_calls") or []
            ],
            cut_off=choice.get("finish_reason") == "length",
            tokens_in=usage.get("prompt_tokens") or 0,
            tokens_cached=cached,
            tokens_out=usage.get("completion_tokens") or 0,
        )
    except (ValueError, KeyError, IndexError, TypeError, AttributeError) as error:
        raise ModelError("the reply was not in the expected shape") from error
