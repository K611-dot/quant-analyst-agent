"""Domain models.

These are the contract between the data providers, the agent's tools, and the
memo renderer. Everything that crosses one of those boundaries is a model here,
so a provider swap never ripples into the agent or the renderer.
"""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class _Base(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Company(_Base):
    """Identity resolved from the SEC's company tickers index."""

    ticker: str
    cik: str = Field(description="10-digit zero-padded SEC Central Index Key")
    name: str


class Filing(_Base):
    """A single SEC submission. `summary` is populated lazily by the fetch tool."""

    form: str = Field(description="e.g. 10-K, 10-Q, 8-K")
    filed_at: date
    accession: str
    primary_document: str
    url: str
    items: str | None = Field(default=None, description="8-K item codes, when present")


class NewsItem(_Base):
    headline: str
    published_at: datetime
    source: str
    url: str


class PricePoint(_Base):
    on: date
    close: float
    volume: int


class PriceSeries(_Base):
    ticker: str
    points: tuple[PricePoint, ...]

    @property
    def latest(self) -> PricePoint | None:
        return self.points[-1] if self.points else None

    def pct_change(self, lookback: int) -> float | None:
        """Percent change over the last `lookback` sessions, or None if too short."""
        if len(self.points) <= lookback:
            return None
        start = self.points[-1 - lookback].close
        if start == 0:
            return None
        return (self.points[-1].close - start) / start * 100.0


class Stance(StrEnum):
    CONSTRUCTIVE = "constructive"
    NEUTRAL = "neutral"
    CAUTIOUS = "cautious"


class Citation(_Base):
    """A claim is only as good as what backs it. Every finding carries one."""

    label: str = Field(description="Human-readable source, e.g. 'FY2025 10-K'")
    url: str


class Finding(_Base):
    claim: str
    evidence: str
    citation: Citation


class Memo(_Base):
    """The deliverable. Shape mirrors the JSON schema the model is constrained to."""

    ticker: str
    company_name: str
    generated_at: datetime
    stance: Stance
    thesis: str
    findings: tuple[Finding, ...]
    risks: tuple[str, ...]
    what_would_change_our_mind: tuple[str, ...]
    confidence: float = Field(ge=0.0, le=1.0)


class Usage(_Base):
    """Token accounting, surfaced so a run's cost is never a surprise."""

    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_input_tokens: int = 0
    cache_creation_input_tokens: int = 0

    def merged_with(self, other: Usage) -> Usage:
        return Usage(
            input_tokens=self.input_tokens + other.input_tokens,
            output_tokens=self.output_tokens + other.output_tokens,
            cache_read_input_tokens=(
                self.cache_read_input_tokens + other.cache_read_input_tokens
            ),
            cache_creation_input_tokens=(
                self.cache_creation_input_tokens + other.cache_creation_input_tokens
            ),
        )


class Research(_Base):
    """Raw material handed to the agent before it starts reasoning."""

    company: Company
    filings: tuple[Filing, ...]
    news: tuple[NewsItem, ...]
    prices: PriceSeries
