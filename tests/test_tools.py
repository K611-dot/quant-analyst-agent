"""Tool dispatch.

Tool arguments come from a language model, which means they are untrusted
input in the ordinary sense: they can be the wrong type, out of range, or
reference something that does not exist. None of that should crash a run.
"""

from __future__ import annotations

import json

from analyst.providers import FixtureProvider
from analyst.providers.fixtures import FIXTURE_COMPANY, FIXTURE_PRICES
from analyst.tools import TOOL_DEFINITIONS, ToolDispatcher


def _dispatcher() -> ToolDispatcher:
    return ToolDispatcher(FixtureProvider(), FIXTURE_COMPANY)


def test_every_tool_definition_is_well_formed() -> None:
    for tool in TOOL_DEFINITIONS:
        assert tool["name"] and tool["description"]
        schema = tool["input_schema"]
        assert schema["type"] == "object"
        # A description that only says what a tool does, without saying when to
        # call it, measurably degrades tool selection.
        assert len(tool["description"]) > 80


def test_list_filings_returns_accessions_read_filing_accepts() -> None:
    d = _dispatcher()
    rows = json.loads(d.dispatch("list_filings", {}))

    body = d.dispatch("read_filing", {"accession": rows[0]["accession"]})
    assert "ACME ROBOTICS" in body
    assert rows[0]["url"] in body  # header carries the citable source


def test_read_filing_works_without_listing_first() -> None:
    """The model does not always call tools in the order the prompt suggests."""
    body = _dispatcher().dispatch("read_filing", {"accession": "0000000001-26-000002"})

    assert "withdrew its full year 2026 revenue guidance" in body


def test_unknown_accession_lists_the_valid_ones() -> None:
    result = _dispatcher().dispatch("read_filing", {"accession": "nope"})

    assert result.startswith("Error:")
    assert "0000000001-26-000004" in result  # tells the model how to recover


def test_missing_required_argument_is_an_error_not_an_exception() -> None:
    assert _dispatcher().dispatch("read_filing", {}).startswith("Error:")


def test_unknown_tool_name_is_reported_not_raised() -> None:
    assert "no tool named" in _dispatcher().dispatch("delete_everything", {})


def test_nonsense_limits_are_clamped_rather_than_crashing() -> None:
    d = _dispatcher()

    assert json.loads(d.dispatch("list_filings", {"limit": "three"}))  # coerced to default
    assert json.loads(d.dispatch("list_filings", {"limit": -5}))  # clamped to >= 1
    assert json.loads(d.dispatch("list_filings", {"limit": 10_000}))  # capped


def test_price_history_summarises_returns() -> None:
    summary = json.loads(_dispatcher().dispatch("price_history", {"sessions": 60}))

    assert summary["sessions_covered"] == 60
    assert summary["period_high"] > summary["period_low"]
    assert summary["return_1m_pct"] is not None


def test_asking_for_more_sessions_than_exist_returns_what_there_is() -> None:
    """Truncating silently would be fine; reporting a wrong window would not."""
    summary = json.loads(_dispatcher().dispatch("price_history", {"sessions": 500}))

    assert summary["sessions_covered"] == len(FIXTURE_PRICES.points)
    # Beyond the available history, a trailing return is unknowable, not zero.
    assert summary["return_12m_pct"] is None


def test_every_call_is_recorded_for_the_run_summary() -> None:
    d = _dispatcher()
    d.dispatch("list_filings", {})
    d.dispatch("recent_news", {})

    assert d.calls == ["list_filings", "recent_news"]
