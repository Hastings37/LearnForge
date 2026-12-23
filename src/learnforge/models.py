from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from learnforge._vendor.nanobot.providers.base import LLMProvider, LLMResponse, ToolCallRequest
from learnforge.config import Endpoint, Settings


def parse_json(text: str) -> dict:
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    value = json.loads(text)
    if not isinstance(value, dict):
        raise ValueError("Expected a JSON object")
    return value


@dataclass
class Budget:
    max_calls: int
    max_output_tokens: int
    calls: int = 0
    output_tokens: int = 0
    input_tokens: int = 0
    reserved_tokens: int = 0
    path: Path | None = field(default=None, repr=False)

    def snapshot(self) -> dict:
        keys = ("max_calls", "max_output_tokens", "calls", "output_tokens", "input_tokens", "reserved_tokens")
        return {k: getattr(self, k) for k in keys}

    def save(self):
        if self.path:
            temporary = self.path.with_suffix(".tmp")
            temporary.write_text(json.dumps(self.snapshot()))
            temporary.replace(self.path)

    def reserve(self, cap: int = 4096) -> int:
        remaining = self.max_output_tokens - self.output_tokens - self.reserved_tokens
        if self.calls >= self.max_calls or (cap and remaining <= 0):
            raise RuntimeError("Task model budget exhausted")
        self.calls += 1
        grant = min(cap, max(remaining, 0))
        self.reserved_tokens += grant
        self.save()
        return grant

    def settle(self, grant: int, output: int, inputs: int = 0):
        self.reserved_tokens -= grant
        self.output_tokens += max(output, 0)
        self.input_tokens += max(inputs, 0)
        self.save()


class HTTPProvider(LLMProvider):
    """OpenAI-compatible transport using nanobot's response and retry contracts."""

    def __init__(
        self, endpoint: Endpoint, budget: Budget, role: str, record=None, *, json_output: bool = False
    ):
        super().__init__(endpoint.api_key, endpoint.base_url)
        self.endpoint = endpoint
        self.budget = budget
        self.role = role
        self.record = record
        self.json_output = json_output

    def get_default_model(self) -> str:
        return self.endpoint.model

    @staticmethod
    def _strip_image_content(messages):
        # A failed visual analysis must not silently succeed after dropping the image.
        return None

    async def chat(
        self, messages: list[dict], tools: list[dict] | None = None, model: str | None = None, **kwargs: Any
    ) -> LLMResponse:
        if not self.endpoint.configured:
            raise ValueError(f"Configure LF_{self.role.upper()}_MODEL and BASE_URL (or LF_CHAT_* for coder)")
        max_tokens = self.budget.reserve(min(kwargs.get("max_tokens", 4096), 4096))
        payload: dict = {
            "model": model or self.endpoint.model,
            "messages": messages,
            "max_tokens": min(kwargs.get("max_tokens", max_tokens), max_tokens),
            "temperature": kwargs.get("temperature", 0.2),
        }
        if tools:
            payload["tools"] = tools
        if self.endpoint.thinking:
            payload["thinking"] = {"type": self.endpoint.thinking}
        if self.json_output and urlsplit(self.endpoint.base_url).hostname == "api.deepseek.com":
            payload["response_format"] = {"type": "json_object"}
        headers = {"Authorization": f"Bearer {self.endpoint.api_key}"} if self.endpoint.api_key else {}
        async with httpx.AsyncClient(timeout=httpx.Timeout(90, connect=15)) as client:
            response = await client.post(
                self.endpoint.base_url.rstrip("/") + "/chat/completions", json=payload, headers=headers
            )
        if response.is_error:
            self.budget.settle(max_tokens, 0)
            # Never include the response body or request headers in task-visible errors.
            raise RuntimeError(f"Model endpoint HTTP {response.status_code} ({self.role})")
        data = response.json()
        if not data.get("choices"):
            raise RuntimeError("Model endpoint returned no choices")
        choice = data["choices"][0]
        message = choice["message"]
        usage = data.get("usage") or {}
        # Providers omitting usage still consume the requested output reservation conservatively.
        output = int(usage.get("completion_tokens", payload["max_tokens"]))
        self.budget.settle(max_tokens, output, int(usage.get("prompt_tokens", 0)))
        calls = []
        for tc in message.get("tool_calls") or []:
            arguments = tc["function"].get("arguments", "{}")
            calls.append(
                ToolCallRequest(
                    id=tc["id"],
                    name=tc["function"]["name"],
                    arguments=json.loads(arguments) if isinstance(arguments, str) else arguments,
                )
            )
        if self.record:
            self.record({"role": self.role, "model": payload["model"], "usage": usage})
        return LLMResponse(
            content=message.get("content"),
            tool_calls=calls,
            usage=usage,
            finish_reason=choice.get("finish_reason", "stop"),
            reasoning_content=message.get("reasoning_content")
            if self.endpoint.thinking == "enabled"
            else None,
        )


class ModelRouter:
    def __init__(self, settings: Settings, record=None, budget_path: Path | None = None):
        self.settings = settings
        self.budget = Budget(settings.max_model_calls, settings.max_output_tokens, path=budget_path)
        if budget_path and budget_path.exists():
            previous = json.loads(budget_path.read_text())
            for key in ("calls", "output_tokens", "input_tokens", "reserved_tokens"):
                setattr(self.budget, key, previous.get(key, 0))
        self.record = record

    @property
    def embedding_key(self) -> str:
        from learnforge.store import identity

        return identity(self.settings.embed.base_url, self.settings.embed.model)

    def provider(self, role: str, *, json_output: bool = False) -> HTTPProvider:
        endpoint = getattr(self.settings, role)
        return HTTPProvider(endpoint, self.budget, role, self.record, json_output=json_output)

    async def complete(self, role: str, system: str, user: str | list, *, json_output: bool = False) -> str:
        response = await self.provider(role, json_output=json_output).chat_with_retry(
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ]
        )
        if response.finish_reason == "error":
            raise RuntimeError((response.content or f"No usable {role} model answer")[:400])
        if not response.content:
            if json_output:
                raise ValueError("The model returned an empty JSON response")
            raise RuntimeError(f"No usable {role} model answer")
        return response.content

    async def embeddings(self, texts: list[str]) -> list[list[float]]:
        endpoint = self.settings.embed
        if not endpoint.configured:
            raise ValueError("Embedding endpoint is not configured")
        self.budget.reserve(0)
        headers = {"Authorization": f"Bearer {endpoint.api_key}"} if endpoint.api_key else {}
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(30, connect=10)) as client:
                response = await client.post(
                    endpoint.base_url.rstrip("/") + "/embeddings",
                    json={"model": endpoint.model, "input": texts, "encoding_format": "float"},
                    headers=headers,
                )
        except httpx.HTTPError as exc:
            raise RuntimeError(f"Embedding request failed ({type(exc).__name__})") from exc
        if response.is_error:
            raise RuntimeError(f"Embedding endpoint HTTP {response.status_code}")
        try:
            data = sorted(response.json()["data"], key=lambda x: x["index"])
            vectors = [x["embedding"] for x in data]
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("Invalid embedding response structure") from exc
        if len(data) != len(texts) or [x["index"] for x in data] != list(range(len(texts))):
            raise ValueError("Embedding response count mismatch")
        if (
            not vectors
            or not vectors[0]
            or any(not isinstance(x, list) or len(x) != len(vectors[0]) for x in vectors)
        ):
            raise ValueError("Embedding response has empty or inconsistent vectors")
        if any(
            any(type(v) not in (int, float) or not math.isfinite(v) for v in vector) or not any(vector)
            for vector in vectors
        ):
            raise ValueError("Embedding vectors must have finite numeric coordinates and nonzero norm")
        return vectors
