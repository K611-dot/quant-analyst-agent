"""Tools the agent can call, and the dispatcher that executes them.

Every tool is read-only. There is nothing here the agent can call that mutates
state, spends money, or reaches a host we did not choose — the tool surface is
the security boundary, and keeping it read-only means a prompt injection buried
in a filing has nothing to reach for.

Descriptions are prescriptive about *when* to call, not just what the tool
does; that is what drives sensible tool selection.
"""

from __future__ import annotations

import json
from typing import Any

from analyst.models import Company, Filing
from analyst.providers.base import ProviderError, ResearchProvider

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "list_filings",
        "description": (
            "List the company's recent material SEC filings (10-K, 10-Q, 8-K, proxy). "
            "Call this first, before reading anything, so you know what exists and can "
            "choose deliberately. Returns form type, filing date, 8-K item codes, and "
            "the accession number you pass to read_filing."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "limit": {
                    "type": "integer",
                    "description": "How many filings to return, most recent first. Default 10.",
                }
            },
            "required": [],
        },
    },
    {
        "name": "read_filing",
        "description": (
            "Read the text of one filing. Call this whenever a claim needs to be "
            "sourced to a primary document — revenue, margin, backlog, concentration, "
            "covenants, guidance. Long filings are truncated; the result says so "
            "explicitly when it happens, and you should not claim completeness in "
            "that case."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "accession": {
                    "type": "string",
                    "description": "Accession number exactly as returned by list_filings.",
                }
            },
            "required": ["accession"],
        },
    },
    {
        "name": "recent_news",
        "description": (
            "Recent headlines about the company. Use these to find out what to look "
            "for in the filings, not as evidence. A headline is a lead; the filing is "
            "the source."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "limit": {
                    "type": "integer",
                    "description": "How many headlines to return. Default 10.",
                }
            },
            "required": [],
        },
    },
    {
        "name": "price_history",
        "description": (
            "Daily closes and traded volume, plus 1-month, 3-month, and 12-month "
            "returns. Use it to see what the market already believes — for example, "
            "whether a disclosure you just read was already priced in."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "sessions": {
                    "type": "integer",
                    "description": "Trailing sessions to summarise. Default 120.",
                }
            },
            "required": [],
        },
    },
]


class ToolDispatcher:
    """Binds tool names to provider calls for one company."""

    def __init__(self, provider: ResearchProvider, company: Company) -> None:
        self._provider = provider
        self._company = company
        self._filings: tuple[Filing, ...] = ()
        self.calls: list[str] = []

    def dispatch(self, name: str, arguments: dict[str, Any]) -> str:
        """Run a tool. Never raises — errors come back as text the agent can react to."""
        self.calls.append(name)
        try:
            handler = getattr(self, f"_tool_{name}", None)
            if handler is None:
                return f"Error: no tool named {name!r}."
            result: str = handler(arguments)
            return result
        except ProviderError as exc:
            # Hand the failure to the model rather than aborting the run; it can
            # route around a single unavailable source.
            return f"Error: {exc}"

    # -- tools ------------------------------------------------------------

    def _tool_list_filings(self, args: dict[str, Any]) -> str:
        limit = _positive_int(args.get("limit"), default=10, cap=25)
        self._filings = self._provider.filings(self._company, limit=limit)
        if not self._filings:
            return "No material filings found for this registrant."
        rows = [
            {
                "accession": f.accession,
                "form": f.form,
                "filed_at": f.filed_at.isoformat(),
                "items": f.items,
                "url": f.url,
            }
            for f in self._filings
        ]
        return json.dumps(rows, indent=2)

    def _tool_read_filing(self, args: dict[str, Any]) -> str:
        accession = str(args.get("accession", "")).strip()
        if not accession:
            return "Error: 'accession' is required."

        # Tolerate the model asking to read before listing.
        if not self._filings:
            self._filings = self._provider.filings(self._company, limit=15)

        match = next((f for f in self._filings if f.accession == accession), None)
        if match is None:
            known = ", ".join(f.accession for f in self._filings) or "none listed yet"
            return f"Error: unknown accession {accession!r}. Known accessions: {known}."

        body = self._provider.filing_text(match)
        if not body:
            return f"Error: {match.form} {accession} returned no readable text."
        header = f"{match.form} filed {match.filed_at.isoformat()} — source: {match.url}\n\n"
        return header + body

    def _tool_recent_news(self, args: dict[str, Any]) -> str:
        limit = _positive_int(args.get("limit"), default=10, cap=25)
        items = self._provider.news(self._company, limit=limit)
        if not items:
            return "No recent headlines found."
        rows = [
            {
                "headline": n.headline,
                "published_at": n.published_at.isoformat(),
                "source": n.source,
                "url": n.url,
            }
            for n in items
        ]
        return json.dumps(rows, indent=2)

    def _tool_price_history(self, args: dict[str, Any]) -> str:
        sessions = _positive_int(args.get("sessions"), default=120, cap=520)
        series = self._provider.prices(self._company, sessions=sessions)
        latest = series.latest
        if latest is None:
            return "No price history available."

        summary = {
            "as_of": latest.on.isoformat(),
            "last_close": latest.close,
            "sessions_covered": len(series.points),
            "return_1m_pct": _round(series.pct_change(21)),
            "return_3m_pct": _round(series.pct_change(63)),
            "return_12m_pct": _round(series.pct_change(252)),
            "period_high": max(p.close for p in series.points),
            "period_low": min(p.close for p in series.points),
        }
        return json.dumps(summary, indent=2)


def _positive_int(value: Any, *, default: int, cap: int) -> int:
    """Coerce a model-supplied argument to a sane bound. Tool args are untrusted."""
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    return max(1, min(parsed, cap))


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, 2)
