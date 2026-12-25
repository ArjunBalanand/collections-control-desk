"""The models that only the evals use: a judge from another company, and a way to slow down.

The product itself runs only on Sarvam. Nothing in the app imports this file.
"""

import os
import threading
import time

import httpx

from ..agent.model import Model, ModelError, ModelReply, read_reply

OPENAI_URL = "https://api.openai.com/v1/chat/completions"
OPENAI_MODEL_NAME = "gpt-6.2-sol"
JUDGE_TIMEOUT_SECONDS = 60  # a judge thinks before it answers, and nobody is waiting on the line


class OpenAIJudge:
    """A judge from outside the Sarvam family, so that it is less likely to share its blind spots.

    It has the same chat method as SarvamModel, so the evals can use either.
    """

    def __init__(self, api_key: str, transport: httpx.BaseTransport | None = None):
        self.api_key = api_key
        self.transport = transport  # only the tests set this, to fake the network

    def chat(self, messages: list[dict], tools: list[dict], call_id: str) -> ModelReply:
        body = {"model": OPENAI_MODEL_NAME, "messages": messages}
        headers = {"Authorization": f"Bearer {self.api_key}"}
        try:
            with httpx.Client(timeout=JUDGE_TIMEOUT_SECONDS, transport=self.transport) as client:
                response = client.post(OPENAI_URL, json=body, headers=headers)
        except httpx.HTTPError as error:
            raise ModelError(type(error).__name__) from error
        if response.status_code != 200:
            raise ModelError(f"status {response.status_code}")
        return read_reply(response)


def openai_key() -> str | None:
    return os.getenv("OPENAI_API_KEY") or None


class Pace:
    """Spaces requests out. Sarvam's pay-as-you-go plan allows 60 a minute, and refuses the rest."""

    def __init__(self, requests_per_minute: int):
        self.gap = 60 / requests_per_minute
        self.next_start = 0.0
        self.lock = threading.Lock()  # several calls run at once, and must queue one at a time

    def wait_for_turn(self) -> None:
        with self.lock:
            start = max(time.monotonic(), self.next_start)
            self.next_start = start + self.gap
        time.sleep(max(0, start - time.monotonic()))


class Paced:
    """Any model, made to wait for its turn before each request."""

    def __init__(self, model: Model, pace: Pace):
        self.model, self.pace = model, pace

    def chat(self, messages: list[dict], tools: list[dict], call_id: str) -> ModelReply:
        self.pace.wait_for_turn()
        return self.model.chat(messages, tools, call_id)
