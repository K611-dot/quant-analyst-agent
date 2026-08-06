"""Headline feed via Google News RSS.

RSS gives us a keyless, stable-enough feed. We only take headline, timestamp,
publisher, and link — the agent is instructed to treat headlines as leads to
verify against filings, never as evidence on their own.
"""

from __future__ import annotations

from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from xml.etree import ElementTree

import httpx

from analyst.cache import DiskCache
from analyst.models import Company, NewsItem
from analyst.providers.base import ProviderError

GOOGLE_NEWS_RSS = "https://news.google.com/rss/search"


class GoogleNewsProvider:
    def __init__(self, client: httpx.Client, cache: DiskCache) -> None:
        self._client = client
        self._cache = cache

    def news(self, company: Company, *, limit: int = 15) -> tuple[NewsItem, ...]:
        # Quoting the registrant name keeps out same-ticker collisions abroad.
        query = f'"{company.name}" OR "{company.ticker}" stock'
        cache_key = f"news:{query}"

        raw = self._cache.get(cache_key)
        if raw is None:
            try:
                response = self._client.get(
                    GOOGLE_NEWS_RSS,
                    params={"q": query, "hl": "en-US", "gl": "US", "ceid": "US:en"},
                )
                response.raise_for_status()
            except httpx.HTTPError as exc:
                raise ProviderError(f"News request failed for {company.ticker}: {exc}") from exc
            raw = response.text
            self._cache.set(cache_key, raw)

        return tuple(_parse_rss(raw)[:limit])


def _parse_rss(raw: str) -> list[NewsItem]:
    try:
        root = ElementTree.fromstring(raw)
    except ElementTree.ParseError as exc:
        raise ProviderError(f"Malformed RSS from news feed: {exc}") from exc

    items: list[NewsItem] = []
    for node in root.iterfind(".//item"):
        title = (node.findtext("title") or "").strip()
        link = (node.findtext("link") or "").strip()
        if not title or not link:
            continue
        items.append(
            NewsItem(
                headline=title,
                published_at=_parse_date(node.findtext("pubDate")),
                source=(node.findtext("source") or "unknown").strip(),
                url=link,
            )
        )
    items.sort(key=lambda i: i.published_at, reverse=True)
    return items


def _parse_date(value: str | None) -> datetime:
    if not value:
        return datetime.now(timezone.utc)
    try:
        parsed = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return datetime.now(timezone.utc)
    # RFC 822 permits naive datetimes; normalise so sorting never raises.
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
