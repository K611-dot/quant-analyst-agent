"""The two-phase research agent.

Phase 1 is an agentic tool loop: the model decides what to read and reads it.
Phase 2 is a single constrained call that turns the gathered evidence into a
memo matching a fixed JSON schema.

Splitting them is the whole design. A tool loop needs freedom to explore; a
deliverable needs a guaranteed shape. Running both in one call would mean
either constraining the exploration or trusting the final turn to hold its
format after a dozen tool results — and the second phase also starts from a
clean context containing only what was actually read, which is why a citation
can be checked against the dossier rather than taken on faith.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from pydantic import ValidationError

from analyst.llm.client import ClaudeClient, text_of
from analyst.llm.prompts import (
    RESEARCH_SYSTEM,
    SYNTHESIS_KICKOFF,
    SYNTHESIS_SYSTEM,
    research_kickoff,
)
from analyst.llm.schemas import MEMO_SCHEMA
from analyst.models import Memo, Usage
from analyst.providers.base import ResearchProvider
from analyst.tools import TOOL_DEFINITIONS, ToolDispatcher


class AgentError(RuntimeError):
    """The agent finished without producing a usable memo."""


@dataclass(slots=True)
class RunReport:
    """What happened during a run, for the CLI to show and tests to assert on."""

    memo: Memo
    usage: Usage
    tool_calls: list[str] = field(default_factory=list)
    research_turns: int = 0


class ResearchAgent:
    def __init__(self, client: ClaudeClient, provider: ResearchProvider, max_turns: int = 12):
        self._client = client
        self._provider = provider
        self._max_turns = max_turns

    def run(self, ticker: str) -> RunReport:
        company = self._provider.resolve(ticker)
        dispatcher = ToolDispatcher(self._provider, company)

        dossier, turns = self._research(company.name, company.ticker, dispatcher)
        memo = self._synthesise(company.name, company.ticker, dossier)

        return RunReport(
            memo=memo,
            usage=self._client.usage,
            tool_calls=dispatcher.calls,
            research_turns=turns,
        )

    # -- phase 1 ----------------------------------------------------------

    def _research(
        self, company_name: str, ticker: str, dispatcher: ToolDispatcher
    ) -> tuple[str, int]:
        """Run the tool loop and return a transcript of everything that was read."""
        messages: list[dict[str, Any]] = [
            {"role": "user", "content": research_kickoff(ticker, company_name)}
        ]
        dossier: list[str] = []

        for turn in range(1, self._max_turns + 1):
            response = self._client.create(
                system=RESEARCH_SYSTEM,
                messages=messages,
                tools=TOOL_DEFINITIONS,
            )

            # A server-side tool hit its iteration cap; re-send to resume.
            if response.stop_reason == "pause_turn":
                messages.append({"role": "assistant", "content": response.content})
                continue

            tool_uses = [b for b in response.content if b.type == "tool_use"]
            if not tool_uses:
                # No more tools requested: the model considers itself done.
                return "\n\n".join(dossier), turn

            messages.append({"role": "assistant", "content": response.content})

            results: list[dict[str, Any]] = []
            for block in tool_uses:
                arguments = dict(block.input) if isinstance(block.input, dict) else {}
                output = dispatcher.dispatch(block.name, arguments)
                dossier.append(
                    f"### tool: {block.name}({_compact(arguments)})\n{output}"
                )
                results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": output,
                        "is_error": output.startswith("Error:"),
                    }
                )

            # All results go back in one user message. Splitting them across
            # several messages teaches the model to stop calling tools in
            # parallel, which makes every later run slower.
            messages.append({"role": "user", "content": results})

        if not dossier:
            raise AgentError(
                f"Agent used all {self._max_turns} turns without reading anything. "
                "Check that the data providers are reachable."
            )
        return "\n\n".join(dossier), self._max_turns

    # -- phase 2 ----------------------------------------------------------

    def _synthesise(self, company_name: str, ticker: str, dossier: str) -> Memo:
        if not dossier.strip():
            raise AgentError("No evidence was gathered; refusing to write a memo.")

        context = (
            f"# Research dossier — {company_name} ({ticker})\n\n"
            f"Everything below was retrieved during this run. It is your only source.\n\n"
            f"{dossier}\n\n---\n\n{SYNTHESIS_KICKOFF}"
        )

        response = self._client.create(
            system=SYNTHESIS_SYSTEM,
            messages=[{"role": "user", "content": context}],
            output_format=MEMO_SCHEMA,
        )

        raw = text_of(response).strip()
        if not raw:
            raise AgentError("Synthesis returned no content.")

        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise AgentError(f"Synthesis returned malformed JSON: {exc}") from exc

        try:
            return Memo(
                ticker=ticker,
                company_name=company_name,
                generated_at=datetime.now(timezone.utc),
                **payload,
            )
        except ValidationError as exc:
            # The schema guarantees shape, not range. A confidence of 1.4 lands
            # here rather than in a rendered memo.
            raise AgentError(f"Synthesis output failed validation: {exc}") from exc


def _compact(arguments: dict[str, Any]) -> str:
    return ", ".join(f"{k}={v!r}" for k, v in sorted(arguments.items()))
