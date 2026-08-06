"""Provider protocol.

The agent never talks to a vendor directly — it talks to a `ResearchProvider`.
That indirection is what lets `--offline` run the entire pipeline against
bundled fixtures, which is how the tests stay fast and hermetic.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from analyst.models import Company, Filing, NewsItem, PriceSeries


class ProviderError(RuntimeError):
    """Upstream data source failed or returned something unusable."""


class TickerNotFoundError(ProviderError):
    """No registrant matched. `hint` lets a provider explain its own limits."""

    def __init__(self, ticker: str, hint: str | None = None) -> None:
        message = f"No registrant matches ticker {ticker!r}."
        super().__init__(f"{message} {hint}" if hint else message)
        self.ticker = ticker


@runtime_checkable
class ResearchProvider(Protocol):
    """Everything the agent can learn about a company from the outside world."""

    def resolve(self, ticker: str) -> Company: ...

    def filings(self, company: Company, *, limit: int = 10) -> tuple[Filing, ...]: ...

    def filing_text(self, filing: Filing, *, max_chars: int = 40_000) -> str: ...

    def news(self, company: Company, *, limit: int = 15) -> tuple[NewsItem, ...]: ...

    def prices(self, company: Company, *, sessions: int = 260) -> PriceSeries: ...
