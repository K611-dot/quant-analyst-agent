"""Agent loop behaviour."""

from __future__ import annotations

import json

import pytest

from analyst.agent import AgentError, ResearchAgent
from analyst.llm.client import RefusalError
from analyst.models import Stance
from tests.conftest import (
    FakeMessage,
    FakeStopDetails,
    FakeTextBlock,
    FakeToolUseBlock,
    FakeUsage,
)

VALID_MEMO = {
    "stance": "cautious",
    "thesis": "Customer concentration and a withdrawn guide outweigh the growth record.",
    "findings": [
        {
            "claim": "Revenue is concentrated in three customers.",
            "evidence": "Top three customers were 61% of FY2025 revenue, up from 54%.",
            "citation": {
                "label": "FY2025 10-K, Item 1",
                "url": "https://example.invalid/acme/10-K-2025.htm",
            },
        }
    ],
    "risks": ["Contracts with the top three customers cancel on 90 days notice."],
    "what_would_change_our_mind": ["Reinstated FY2026 guidance with backlog growth."],
    "confidence": 0.55,
}


def _memo_response(payload: dict[str, object] | None = None) -> FakeMessage:
    return FakeMessage(content=[FakeTextBlock(json.dumps(payload or VALID_MEMO))])


def test_agent_runs_tools_then_synthesises(make_client, provider) -> None:  # type: ignore[no-untyped-def]
    script = [
        FakeMessage(content=[FakeToolUseBlock(id="t1", name="list_filings", input={"limit": 3})]),
        FakeMessage(
            content=[
                FakeToolUseBlock(
                    id="t2",
                    name="read_filing",
                    input={"accession": "0000000001-26-000004"},
                )
            ]
        ),
        FakeMessage(content=[FakeTextBlock("I have enough to write.")]),
        _memo_response(),
    ]
    client, fake = make_client(script)

    report = ResearchAgent(client, provider, max_turns=6).run("ACME")

    assert report.tool_calls == ["list_filings", "read_filing"]
    assert report.memo.stance is Stance.CAUTIOUS
    assert report.memo.ticker == "ACME"
    assert report.memo.company_name == "Acme Robotics Inc."
    assert len(report.memo.findings) == 1
    # 3 research turns + 1 synthesis call.
    assert len(fake.messages.requests) == 4


def test_parallel_tool_results_go_back_in_one_message(make_client, provider) -> None:  # type: ignore[no-untyped-def]
    """Splitting parallel results across messages trains the model out of parallelism."""
    script = [
        FakeMessage(
            content=[
                FakeToolUseBlock(id="a", name="list_filings", input={}),
                FakeToolUseBlock(id="b", name="recent_news", input={}),
                FakeToolUseBlock(id="c", name="price_history", input={}),
            ]
        ),
        FakeMessage(content=[FakeTextBlock("Done reading.")]),
        _memo_response(),
    ]
    client, fake = make_client(script)

    ResearchAgent(client, provider, max_turns=6).run("ACME")

    second_request = fake.messages.requests[1]
    user_turns = [m for m in second_request["messages"] if m["role"] == "user"]
    tool_result_turns = [m for m in user_turns if isinstance(m["content"], list) and m["content"]]
    assert len(tool_result_turns) == 1
    assert len(tool_result_turns[0]["content"]) == 3


def test_synthesis_call_carries_the_schema_and_no_tools(make_client, provider) -> None:  # type: ignore[no-untyped-def]
    script = [
        FakeMessage(content=[FakeTextBlock("Nothing to read, writing now.")]),
        _memo_response(),
    ]
    # The loop returns on the first turn with an empty dossier, so it must fail
    # rather than write an unsourced memo. Give it one tool call first.
    script.insert(0, FakeMessage(content=[FakeToolUseBlock("t", "list_filings", {})]))
    client, fake = make_client(script)

    ResearchAgent(client, provider, max_turns=6).run("ACME")

    synthesis = fake.messages.requests[-1]
    assert "tools" not in synthesis
    assert synthesis["output_config"]["format"]["type"] == "json_schema"
    assert synthesis["output_config"]["effort"] == "high"


def test_refuses_to_write_without_evidence(make_client, provider) -> None:  # type: ignore[no-untyped-def]
    """An empty dossier must fail loudly, not produce a confident memo from nothing."""
    client, _ = make_client([FakeMessage(content=[FakeTextBlock("I already know this one.")])])

    with pytest.raises(AgentError, match="No evidence"):
        ResearchAgent(client, provider, max_turns=6).run("ACME")


def test_tool_error_is_handed_back_to_the_model(make_client, provider) -> None:  # type: ignore[no-untyped-def]
    """One bad tool call should not abort a run the model can route around."""
    script = [
        FakeMessage(
            content=[FakeToolUseBlock("t1", "read_filing", {"accession": "does-not-exist"})]
        ),
        FakeMessage(content=[FakeToolUseBlock("t2", "list_filings", {})]),
        FakeMessage(content=[FakeTextBlock("Recovered.")]),
        _memo_response(),
    ]
    client, fake = make_client(script)

    report = ResearchAgent(client, provider, max_turns=6).run("ACME")

    error_result = fake.messages.requests[1]["messages"][-1]["content"][0]
    assert error_result["is_error"] is True
    assert "unknown accession" in error_result["content"]
    assert report.memo.ticker == "ACME"


def test_pause_turn_is_resumed_not_treated_as_completion(make_client, provider) -> None:  # type: ignore[no-untyped-def]
    script = [
        FakeMessage(content=[FakeToolUseBlock("t1", "list_filings", {})]),
        FakeMessage(content=[FakeTextBlock("partial")], stop_reason="pause_turn"),
        FakeMessage(content=[FakeTextBlock("Now done.")]),
        _memo_response(),
    ]
    client, fake = make_client(script)

    report = ResearchAgent(client, provider, max_turns=6).run("ACME")

    assert len(fake.messages.requests) == 4
    assert report.research_turns == 3


def test_refusal_raises_before_content_is_read(make_client, provider) -> None:  # type: ignore[no-untyped-def]
    script = [
        FakeMessage(
            content=[],
            stop_reason="refusal",
            stop_details=FakeStopDetails(category="cyber", explanation="declined"),
        )
    ]
    client, _ = make_client(script)

    with pytest.raises(RefusalError) as exc:
        ResearchAgent(client, provider, max_turns=6).run("ACME")
    assert exc.value.category == "cyber"


def test_out_of_range_confidence_is_rejected(make_client, provider) -> None:  # type: ignore[no-untyped-def]
    """The JSON schema cannot express 0..1, so validation has to catch it."""
    bad = dict(VALID_MEMO, confidence=1.4)
    script = [
        FakeMessage(content=[FakeToolUseBlock("t", "list_filings", {})]),
        FakeMessage(content=[FakeTextBlock("done")]),
        _memo_response(bad),
    ]
    client, _ = make_client(script)

    with pytest.raises(AgentError, match="failed validation"):
        ResearchAgent(client, provider, max_turns=6).run("ACME")


def test_malformed_json_from_synthesis_is_reported_clearly(make_client, provider) -> None:  # type: ignore[no-untyped-def]
    script = [
        FakeMessage(content=[FakeToolUseBlock("t", "list_filings", {})]),
        FakeMessage(content=[FakeTextBlock("done")]),
        FakeMessage(content=[FakeTextBlock("{not json")]),
    ]
    client, _ = make_client(script)

    with pytest.raises(AgentError, match="malformed JSON"):
        ResearchAgent(client, provider, max_turns=6).run("ACME")


def test_usage_accumulates_across_every_turn(make_client, provider) -> None:  # type: ignore[no-untyped-def]
    script = [
        FakeMessage(
            content=[FakeToolUseBlock("t", "list_filings", {})],
            usage=FakeUsage(input_tokens=1_000, output_tokens=200),
        ),
        FakeMessage(
            content=[FakeTextBlock("done")],
            usage=FakeUsage(input_tokens=2_000, output_tokens=300, cache_read_input_tokens=900),
        ),
        FakeMessage(
            content=[FakeTextBlock(json.dumps(VALID_MEMO))],
            usage=FakeUsage(input_tokens=3_000, output_tokens=400),
        ),
    ]
    client, _ = make_client(script)

    report = ResearchAgent(client, provider, max_turns=6).run("ACME")

    assert report.usage.input_tokens == 6_000
    assert report.usage.output_tokens == 900
    assert report.usage.cache_read_input_tokens == 900
