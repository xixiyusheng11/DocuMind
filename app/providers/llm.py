from __future__ import annotations

import json
from collections.abc import AsyncIterator

import httpx

from app.core.config import settings


class DeepSeekChatProvider:
    """Streaming chat completion client for DeepSeek's OpenAI-compatible API."""

    def __init__(self) -> None:
        self._client = httpx.AsyncClient(
            base_url=settings.deepseek_base_url,
            timeout=httpx.Timeout(
                settings.deepseek_timeout_seconds, connect=10.0
            ),
            trust_env=settings.use_system_proxy,
        )

    async def stream_chat(self, messages: list[dict]) -> AsyncIterator[dict]:
        if not settings.deepseek_api_key:
            raise RuntimeError("DEEPSEEK_API_KEY is not configured")

        payload = {
            "model": settings.deepseek_chat_model,
            "messages": messages,
            "stream": True,
            "temperature": 0.2,
        }
        headers = {
            "Authorization": f"Bearer {settings.deepseek_api_key}",
            "Content-Type": "application/json",
        }

        async with self._client.stream(
            "POST", "/chat/completions", json=payload, headers=headers
        ) as response:
            if response.status_code >= 400:
                body = await response.aread()
                raise RuntimeError(
                    f"Chat API error {response.status_code}: {body[:500]!r}"
                )

            async for line in response.aiter_lines():
                if not line.startswith("data:"):
                    continue
                data = line.removeprefix("data:").strip()
                if not data or data == "[DONE]":
                    if data == "[DONE]":
                        break
                    continue

                try:
                    chunk = json.loads(data)
                except json.JSONDecodeError:
                    continue

                usage = chunk.get("usage")
                if usage:
                    yield {
                        "type": "usage",
                        "prompt_tokens": usage.get("prompt_tokens"),
                        "completion_tokens": usage.get("completion_tokens"),
                    }

                choices = chunk.get("choices") or []
                if not choices:
                    continue
                delta = choices[0].get("delta") or {}
                content = delta.get("content")
                if content:
                    yield {"type": "delta", "content": content}

    async def aclose(self) -> None:
        await self._client.aclose()
