"""Composes the three live sources into one `ResearchProvider`."""

from __future__ import annotations

from contextlib import AbstractContextManager
from types import TracebackType

import httpx

from analyst.cache import DiskCache, NullCache
from analyst.config import Settings
from analyst.models import Company, Filing, NewsItem, PriceSeries
from analyst.providers.edgar import EdgarProvider
from analyst.providers.news import GoogleNewsProvider
from analyst.providers.prices import StooqPriceProvider


class LiveProvider(AbstractContextManager["LiveProvider"]):
    """EDGAR for filings, Stooq for prices, Google News for headlines."""

    def __init__(self, settings: Settings, *, use_cache: bool = True) -> None:
        self._client = httpx.Client(
            timeout=settings.http_timeout,
            follow_redirects=True,
            headers={
                # SEC rejects requests without this; the others tolerate it.
                "User-Agent": settings.sec_user_agent,
                "Accept-Encoding": "gzip, deflate",
            },
        )
        cache: DiskCache = DiskCache(settings.cache_dir) if use_cache else NullCache()
        self._edgar = EdgarProvider(self._client, cache)
        self._prices = StooqPriceProvider(self._client, cache)
        self._news = GoogleNewsProvider(self._client, cache)

    def resolve(self, ticker: str) -> Company:
        return self._edgar.resolve(ticker)

    def filings(self, company: Company, *, limit: int = 10) -> tuple[Filing, ...]:
        return self._edgar.filings(company, limit=limit)

    def filing_text(self, filing: Filing, *, max_chars: int = 40_000) -> str:
        return self._edgar.filing_text(filing, max_chars=max_chars)

    def news(self, company: Company, *, limit: int = 15) -> tuple[NewsItem, ...]:
        return self._news.news(company, limit=limit)

    def prices(self, company: Company, *, sessions: int = 260) -> PriceSeries:
        return self._prices.prices(company, sessions=sessions)

    def close(self) -> None:
        self._client.close()

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()
