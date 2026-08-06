"""Daily price history from Stooq.

Chosen deliberately over a keyed vendor: the whole project stays runnable by
anyone who clones it, with no signup step between them and a working demo.
"""

from __future__ import annotations

import csv
import io
from datetime import date

import httpx

from analyst.cache import DiskCache
from analyst.models import Company, PricePoint, PriceSeries
from analyst.providers.base import ProviderError

STOOQ_URL = "https://stooq.com/q/d/l/"


class StooqPriceProvider:
    def __init__(self, client: httpx.Client, cache: DiskCache) -> None:
        self._client = client
        self._cache = cache

    def prices(self, company: Company, *, sessions: int = 260) -> PriceSeries:
        # Stooq namespaces US listings with a `.us` suffix and lowercases symbols.
        symbol = f"{company.ticker.lower()}.us"
        cache_key = f"stooq:{symbol}"

        raw = self._cache.get(cache_key)
        if raw is None:
            try:
                response = self._client.get(STOOQ_URL, params={"s": symbol, "i": "d"})
                response.raise_for_status()
            except httpx.HTTPError as exc:
                raise ProviderError(f"Price request failed for {symbol}: {exc}") from exc
            raw = response.text
            # Stooq answers unknown symbols with a 200 and a one-line body.
            if "Date" not in raw.split("\n", 1)[0]:
                raise ProviderError(f"Stooq has no daily series for {symbol!r}.")
            self._cache.set(cache_key, raw)

        points = _parse_csv(raw)
        return PriceSeries(ticker=company.ticker, points=tuple(points[-sessions:]))


def _parse_csv(raw: str) -> list[PricePoint]:
    points: list[PricePoint] = []
    for row in csv.DictReader(io.StringIO(raw)):
        try:
            points.append(
                PricePoint(
                    on=date.fromisoformat(row["Date"]),
                    close=float(row["Close"]),
                    volume=int(float(row["Volume"] or 0)),
                )
            )
        except (KeyError, ValueError):
            # Holidays and halts show up as rows with empty numeric fields.
            continue
    points.sort(key=lambda p: p.on)
    return points
