"""Thin wrapper over the Anthropic SDK.

Deliberately thin. The SDK already handles retries, backoff, and typed errors,
so this adds only what the SDK cannot know about: our model defaults, running
token accounting, and a refusal check that runs before anything reads
`response.content`.
"""

from __future__ import annotations

from typing import Any

import anthropic

from analyst.config import Settings
from analyst.models import Usage


class RefusalError(RuntimeError):
    """The model declined the request. Content is empty or partial; do not read it."""

    def __init__(self, category: str | None, explanation: str | None) -> None:
        detail = explanation or "no explanation provided"
        super().__init__(f"Model declined the request (category={category}): {detail}")
        self.category = category


class ClaudeClient:
    """Issues Messages API calls and keeps a running usage tally."""

    def __init__(self, settings: Settings, client: anthropic.Anthropic | None = None) -> None:
        self._settings = settings
        self._client = client or anthropic.Anthropic(api_key=settings.require_api_key())
        self.usage = Usage()

    def create(
        self,
        *,
        system: str | list[dict[str, Any]],
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        output_format: dict[str, Any] | None = None,
        max_tokens: int = 16_000,
    ) -> anthropic.types.Message:
        """One turn. Raises RefusalError rather than returning empty content."""
        output_config: dict[str, Any] = {"effort": self._settings.effort}
        if output_format is not None:
            output_config["format"] = output_format

        kwargs: dict[str, Any] = {
            "model": self._settings.model,
            "max_tokens": max_tokens,
            "system": system,
            "messages": messages,
            "thinking": {"type": "adaptive"},
            "output_config": output_config,
        }
        if tools:
            kwargs["tools"] = tools

        # Annotated because kwargs is dict[str, Any], which erases the SDK's
        # return type through the ** expansion.
        response: anthropic.types.Message = self._client.messages.create(**kwargs)
        self._record(response)

        # Check before any caller touches content: on a refusal, content is
        # empty (pre-output) or a truncated partial, and indexing it would
        # either raise or silently produce a half-formed memo.
        if response.stop_reason == "refusal":
            details = getattr(response, "stop_details", None)
            raise RefusalError(
                getattr(details, "category", None),
                getattr(details, "explanation", None),
            )
        return response

    def _record(self, response: anthropic.types.Message) -> None:
        usage = response.usage
        self.usage = self.usage.merged_with(
            Usage(
                input_tokens=usage.input_tokens or 0,
                output_tokens=usage.output_tokens or 0,
                cache_read_input_tokens=getattr(usage, "cache_read_input_tokens", 0) or 0,
                cache_creation_input_tokens=getattr(usage, "cache_creation_input_tokens", 0) or 0,
            )
        )


def text_of(response: anthropic.types.Message) -> str:
    """Concatenate the text blocks, ignoring thinking and tool_use blocks."""
    return "".join(block.text for block in response.content if block.type == "text")
