from __future__ import annotations

import json
from typing import Any

import httpx
import openai

from app.brain.providers.base import (
    LLMProvider,
    LLMProviderError,
    LLMResponse,
    Message,
    ToolCall,
    ToolSpec,
)


from app.core.privacy import allows_cloud, contains_likely_secret, is_loopback_url


class OpenAICompatibleProvider(LLMProvider):
    def __init__(
        self,
        name: str,
        model: str,
        api_key: str,
        base_url: str | None = None,
        timeout: float = 30.0,
        supports_tools: bool = True,
    ) -> None:
        self.name = name
        self.model = model
        self.supports_tools = supports_tools
        self.is_local = name == "ollama" and is_loopback_url(base_url)

        self.client = openai.AsyncOpenAI(
            api_key=api_key or "not-required",
            base_url=base_url,
            timeout=timeout,
            max_retries=0,
            **({"http_client": httpx.AsyncClient(trust_env=False)} if self.is_local else {}),
        )

    async def complete(
        self,
        messages: list[Message],
        tools: list[ToolSpec] | None = None,
        temperature: float = 0.6,
    ) -> LLMResponse:
        has_images = any(message.image_urls for message in messages)
        if not self.is_local:
            if not allows_cloud(has_images=has_images):
                raise LLMProviderError("Cloud request blocked: explicit permission required.")
            if any(contains_likely_secret(message.content) for message in messages):
                raise LLMProviderError("Cloud request blocked: possible credential in text.")
            # A photo grant covers exactly one explicit photo and its question.
            if has_images:
                images = [url for message in messages for url in message.image_urls]
                if len(images) != 1 or len(messages) != 1 or tools or not images[0].startswith("data:image/"):
                    raise LLMProviderError("Cloud request blocked: unexpected photo payload.")
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [self._to_openai_message(message) for message in messages],
            "temperature": temperature,
        }

        if tools and self.supports_tools:
            payload["tools"] = [tool.to_openai_format() for tool in tools]

        try:
            response = await self.client.chat.completions.create(**payload)
        except openai.APIError as exc:
            status = getattr(exc, "status_code", None)
            cooldown = 0.0
            if status in (401, 403, 404):
                cooldown = 120.0
            elif status == 429:
                cooldown = 60.0
            elif status is not None and status >= 500:
                cooldown = 15.0
            elif isinstance(exc, openai.APIConnectionError):
                cooldown = 10.0
            raise LLMProviderError(
                f"[{self.name}] API error ({status or type(exc).__name__})", retry_after=cooldown
            ) from exc
        except Exception as exc:
            raise LLMProviderError(
                f"[{self.name}] request failed ({type(exc).__name__})"
            ) from exc

        if not response.choices:
            raise LLMProviderError(f"[{self.name}] returned no choices")

        message = response.choices[0].message

        return LLMResponse(
            content=message.content or "",
            tool_calls=self._parse_tool_calls(message.tool_calls),
            provider_name=self.name,
            model=self.model,
        )

    def _parse_tool_calls(self, calls: Any) -> list[ToolCall]:
        tool_calls: list[ToolCall] = []

        for call in calls or []:
            if call.type != "function":
                raise LLMProviderError(f"[{self.name}] unsupported tool call")
            try:
                arguments = json.loads(call.function.arguments or "{}")
            except (TypeError, ValueError) as exc:
                raise LLMProviderError(f"[{self.name}] invalid tool arguments") from exc
            if not isinstance(arguments, dict):
                raise LLMProviderError(f"[{self.name}] tool arguments must be an object")

            extra = getattr(call, "extra_content", None)
            tool_calls.append(
                ToolCall(
                    id=call.id,
                    name=call.function.name,
                    arguments=arguments,
                    provider_name=self.name,
                    extra_content=extra if isinstance(extra, dict) else {},
                )
            )

        return tool_calls

    def _to_openai_message(self, message: Message) -> dict[str, Any]:
        if message.role == "user" and message.image_urls:
            content: list[dict[str, Any]] = []

            if message.content:
                content.append(
                    {
                        "type": "text",
                        "text": message.content,
                    }
                )

            content.extend(
                {
                    "type": "image_url",
                    "image_url": {"url": url},
                }
                for url in message.image_urls
            )

            return {
                "role": "user",
                "content": content,
            }

        payload: dict[str, Any] = {
            "role": message.role,
            "content": message.content,
        }

        if message.role == "tool":
            payload.update(
                {
                    "tool_call_id": message.tool_call_id,
                    "name": message.name,
                }
            )

        if message.role == "assistant" and message.tool_calls:
            payload["tool_calls"] = [
                {
                    "id": call.id,
                    "type": "function",
                    "function": {
                        "name": call.name,
                        "arguments": json.dumps(call.arguments),
                    },
                    **(
                        {"extra_content": call.extra_content}
                        if call.provider_name == self.name and call.extra_content
                        else {}
                    ),
                }
                for call in message.tool_calls
            ]

        return payload
