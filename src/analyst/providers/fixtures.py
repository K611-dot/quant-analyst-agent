"""Offline provider backed by a bundled fixture.

Two jobs. First, tests get a deterministic world without touching the network.
Second, anyone evaluating this repo can run the full pipeline end to end with
`--offline` and no credentials, and see real output instead of a screenshot.

The fixture company is fictional on purpose — no risk of a stale snapshot of a
real issuer being mistaken for current research.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from analyst.models import Company, Filing, NewsItem, PricePoint, PriceSeries
from analyst.providers.base import TickerNotFound

FIXTURE_COMPANY = Company(ticker="ACME", cik="0000000001", name="Acme Robotics Inc.")

_BASE = date(2026, 1, 2)

FIXTURE_FILINGS: tuple[Filing, ...] = (
    Filing(
        form="10-K",
        filed_at=date(2026, 2, 14),
        accession="0000000001-26-000004",
        primary_document="acme-20251231.htm",
        url="https://example.invalid/acme/10-K-2025.htm",
        items=None,
    ),
    Filing(
        form="8-K",
        filed_at=date(2026, 1, 21),
        accession="0000000001-26-000002",
        primary_document="acme-8k-20260121.htm",
        url="https://example.invalid/acme/8-K-20260121.htm",
        items="2.02,7.01",
    ),
    Filing(
        form="10-Q",
        filed_at=date(2025, 11, 5),
        accession="0000000001-25-000019",
        primary_document="acme-20250930.htm",
        url="https://example.invalid/acme/10-Q-Q3-2025.htm",
        items=None,
    ),
)

_FILING_TEXT: dict[str, str] = {
    "0000000001-26-000004": (
        "ACME ROBOTICS INC. — ANNUAL REPORT ON FORM 10-K, FISCAL YEAR ENDED DECEMBER 31, 2025\n\n"
        "Item 1. Business. Acme Robotics designs and sells warehouse automation systems. "
        "Revenue is concentrated: our three largest customers represented 61% of fiscal 2025 "
        "revenue, up from 54% in fiscal 2024.\n\n"
        "Item 1A. Risk Factors. A loss of, or material reduction in orders from, any of our "
        "three largest customers would materially harm results. Our contracts with these "
        "customers are generally cancellable on 90 days notice.\n\n"
        "Item 7. Management's Discussion and Analysis. Revenue for fiscal 2025 was $412.6 "
        "million, an increase of 18% over fiscal 2024. Gross margin was 41.2%, down from "
        "44.8%, primarily due to component cost inflation and a shift in mix toward lower "
        "margin installation services. Operating cash flow was $38.1 million. We ended the "
        "year with $96.4 million in cash and $180.0 million of senior notes maturing in 2028.\n\n"
        "Backlog at December 31, 2025 was $268 million compared with $301 million a year "
        "earlier, reflecting slower order intake in the second half."
    ),
    "0000000001-26-000002": (
        "ACME ROBOTICS INC. — FORM 8-K, JANUARY 21, 2026\n\n"
        "Item 2.02 Results of Operations. On January 21, 2026 the Company announced "
        "preliminary fourth quarter revenue of $104 million, below its prior guidance range "
        "of $112 to $118 million, citing delayed customer site readiness.\n\n"
        "Item 7.01 Regulation FD Disclosure. The Company withdrew its full year 2026 revenue "
        "guidance pending completion of an operational review."
    ),
    "0000000001-25-000019": (
        "ACME ROBOTICS INC. — FORM 10-Q, QUARTER ENDED SEPTEMBER 30, 2025\n\n"
        "Revenue for the quarter was $101.3 million, up 9% year over year. Gross margin was "
        "40.1%. Days sales outstanding increased to 74 days from 61 days a year earlier."
    ),
}

FIXTURE_NEWS: tuple[NewsItem, ...] = (
    NewsItem(
        headline="Acme Robotics pulls 2026 guidance after Q4 revenue miss",
        published_at=datetime(2026, 1, 21, 13, 5, tzinfo=timezone.utc),
        source="Reuters",
        url="https://example.invalid/news/acme-guidance-withdrawn",
    ),
    NewsItem(
        headline="Warehouse automation orders soften as retailers trim capex",
        published_at=datetime(2026, 1, 9, 8, 30, tzinfo=timezone.utc),
        source="Bloomberg",
        url="https://example.invalid/news/automation-capex",
    ),
    NewsItem(
        headline="Acme Robotics names new COO from Honeywell",
        published_at=datetime(2025, 12, 2, 11, 0, tzinfo=timezone.utc),
        source="Company press release",
        url="https://example.invalid/news/acme-coo",
    ),
)


def _fixture_prices() -> PriceSeries:
    """A deterministic series with a visible drawdown around the 8-K date."""
    points: list[PricePoint] = []
    close = 58.0
    for i in range(120):
        on = _BASE + timedelta(days=i)
        if on.weekday() >= 5:  # skip weekends so the series looks like sessions
            continue
        # Mild uptrend, then a step-down where the guidance was withdrawn.
        close = close * (1.0022 if i < 19 else 0.9995)
        if i == 19:
            close *= 0.79
        points.append(PricePoint(on=on, close=round(close, 2), volume=1_200_000 + i * 4_137))
    return PriceSeries(ticker="ACME", points=tuple(points))


FIXTURE_PRICES = _fixture_prices()


class FixtureProvider:
    """Implements `ResearchProvider` against the constants above."""

    def resolve(self, ticker: str) -> Company:
        if ticker.strip().upper() != FIXTURE_COMPANY.ticker:
            raise TickerNotFound(
                f"{ticker} (offline mode only knows {FIXTURE_COMPANY.ticker})"
            )
        return FIXTURE_COMPANY

    def filings(self, company: Company, *, limit: int = 10) -> tuple[Filing, ...]:
        return FIXTURE_FILINGS[:limit]

    def filing_text(self, filing: Filing, *, max_chars: int = 40_000) -> str:
        return _FILING_TEXT.get(filing.accession, "")[:max_chars]

    def news(self, company: Company, *, limit: int = 15) -> tuple[NewsItem, ...]:
        return FIXTURE_NEWS[:limit]

    def prices(self, company: Company, *, sessions: int = 260) -> PriceSeries:
        return PriceSeries(ticker=company.ticker, points=FIXTURE_PRICES.points[-sessions:])
