"""Shared fixtures.

The fake Anthropic client is the important piece here: it lets every agent test
script an exact sequence of model turns, so the loop's behaviour is asserted
rather than observed. No test in this suite touches the network or the API.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

import anthropic
import pytest

from analyst.config import Settings
from analyst.llm.client import ClaudeClient
from analyst.providers import FixtureProvider


@dataclass
class FakeTextBlock:
    text: str
    type: str = "text"


@dataclass
class FakeToolUseBlock:
    id: str
    name: str
    input: dict[str, Any]
    type: str = "tool_use"


@dataclass
class FakeUsage:
    input_tokens: int = 100
    output_tokens: int = 50
    cache_read_input_tokens: int = 0
    cache_creation_input_tokens: int = 0


@dataclass
class FakeStopDetails:
    category: str | None = None
    explanation: str | None = None


@dataclass
class FakeMessage:
    content: list[Any]
    stop_reason: str = "end_turn"
    usage: FakeUsage = field(default_factory=FakeUsage)
    stop_details: FakeStopDetails | None = None


class FakeMessages:
    """Pops one scripted response per call and records the request."""

    def __init__(self, script: list[FakeMessage]) -> None:
        self._script = list(script)
        self.requests: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> FakeMessage:
        # Snapshot, don't alias. The agent mutates one messages list across the
        # whole loop, so recording the reference would make every turn's
        # "history" show the final state and quietly invalidate assertions.
        self.requests.append(deepcopy(kwargs))
        if not self._script:
            raise AssertionError(
                f"Agent made {len(self.requests)} model calls but only "
                f"{len(self.requests) - 1} were scripted."
            )
        return self._script.pop(0)


class FakeAnthropic:
    def __init__(self, script: list[FakeMessage]) -> None:
        self.messages = FakeMessages(script)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        api_key="test-key",
        model="claude-opus-5",
        effort="high",
        sec_user_agent="test-agent test@example.com",
        cache_dir=tmp_path / "cache",
        http_timeout=5.0,
        max_agent_turns=6,
    )


@pytest.fixture
def provider() -> FixtureProvider:
    return FixtureProvider()


@pytest.fixture
def make_client(settings: Settings):  # type: ignore[no-untyped-def]
    """Build a ClaudeClient wired to a scripted fake transport."""

    def _make(script: list[FakeMessage]) -> tuple[ClaudeClient, FakeAnthropic]:
        fake = FakeAnthropic(script)
        client = ClaudeClient(settings, client=cast(anthropic.Anthropic, fake))
        return client, fake

    return _make
