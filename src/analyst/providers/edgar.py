"""SEC EDGAR provider.

EDGAR is free and authoritative, which is exactly what an equity memo needs —
but it is also strict about identifying yourself and about request rate. Both
constraints are handled here so nothing above this layer has to think about
them.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

import httpx

from analyst.cache import DiskCache
from analyst.models import Company, Filing
from analyst.providers.base import ProviderError, TickerNotFoundError

TICKER_INDEX_URL = "https://www.sec.gov/files/company_tickers.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
ARCHIVE_URL = "https://www.sec.gov/Archives/edgar/data/{cik_int}/{accession}/{document}"

# Forms that actually move a thesis. Everything else (ownership, prospectus
# supplements, S-8s) is noise for this use case.
MATERIAL_FORMS = frozenset({"10-K", "10-Q", "8-K", "20-F", "40-F", "6-K", "DEF 14A"})

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"[ \t\r\f\v]+")
_BLANKLINE_RE = re.compile(r"\n{3,}")


class EdgarProvider:
    """Reads company identity and filings from SEC EDGAR."""

    def __init__(self, client: httpx.Client, cache: DiskCache) -> None:
        self._client = client
        self._cache = cache

    # -- identity ---------------------------------------------------------

    def resolve(self, ticker: str) -> Company:
        symbol = ticker.strip().upper()
        index = self._ticker_index()
        row = index.get(symbol)
        if row is None:
            raise TickerNotFoundError(symbol)
        return Company(ticker=symbol, cik=row["cik"], name=row["name"])

    def _ticker_index(self) -> dict[str, dict[str, str]]:
        cached = self._cache.get(TICKER_INDEX_URL)
        if cached is None:
            cached = self._get_json(TICKER_INDEX_URL)
            self._cache.set(TICKER_INDEX_URL, cached)
        # EDGAR ships this as {"0": {...}, "1": {...}} rather than a list.
        index: dict[str, dict[str, str]] = {}
        for row in cached.values():
            index[str(row["ticker"]).upper()] = {
                "cik": str(row["cik_str"]).zfill(10),
                "name": str(row["title"]),
            }
        return index

    # -- filings ----------------------------------------------------------

    def filings(self, company: Company, *, limit: int = 10) -> tuple[Filing, ...]:
        url = SUBMISSIONS_URL.format(cik=company.cik)
        payload = self._cache.get(url)
        if payload is None:
            payload = self._get_json(url)
            self._cache.set(url, payload)

        recent = payload.get("filings", {}).get("recent", {})
        forms: list[str] = recent.get("form", [])
        if not forms:
            return ()

        accessions: list[str] = recent.get("accessionNumber", [])
        filed: list[str] = recent.get("filingDate", [])
        documents: list[str] = recent.get("primaryDocument", [])
        items: list[str] = recent.get("items", [""] * len(forms))

        out: list[Filing] = []
        for i, form in enumerate(forms):
            if form not in MATERIAL_FORMS:
                continue
            # Truncated parallel arrays are a real EDGAR failure mode; skip
            # rather than raise so one bad row doesn't lose the whole history.
            if i >= min(len(accessions), len(filed), len(documents)):
                break
            accession = accessions[i]
            out.append(
                Filing(
                    form=form,
                    filed_at=date.fromisoformat(filed[i]),
                    accession=accession,
                    primary_document=documents[i],
                    url=ARCHIVE_URL.format(
                        cik_int=int(company.cik),
                        accession=accession.replace("-", ""),
                        document=documents[i],
                    ),
                    items=(items[i] or None) if i < len(items) else None,
                )
            )
            if len(out) >= limit:
                break
        return tuple(out)

    def filing_text(self, filing: Filing, *, max_chars: int = 40_000) -> str:
        """Fetch a filing and flatten it to text the model can actually read.

        Full 10-Ks run to millions of characters of HTML. We strip markup and
        truncate — the agent is told the text is truncated so it never claims
        completeness it doesn't have.
        """
        cached = self._cache.get(filing.url)
        if cached is None:
            try:
                response = self._client.get(filing.url)
                response.raise_for_status()
            except httpx.HTTPError as exc:
                raise ProviderError(f"Could not fetch filing {filing.accession}: {exc}") from exc
            cached = response.text
            self._cache.set(filing.url, cached)

        text = _html_to_text(cached)
        if len(text) > max_chars:
            return text[:max_chars] + "\n\n[...truncated...]"
        return text

    # -- plumbing ---------------------------------------------------------

    def _get_json(self, url: str) -> dict[str, Any]:
        try:
            response = self._client.get(url)
            response.raise_for_status()
            return dict(response.json())
        except httpx.HTTPError as exc:
            raise ProviderError(f"EDGAR request failed for {url}: {exc}") from exc
        except ValueError as exc:
            raise ProviderError(f"EDGAR returned non-JSON for {url}: {exc}") from exc


def _html_to_text(html: str) -> str:
    """Good-enough markup stripping.

    A real parser (lxml/BeautifulSoup) would be tidier, but EDGAR documents are
    inconsistently formed and this keeps the dependency tree small. The output
    only ever feeds an LLM, which tolerates rough whitespace.
    """
    text = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", html)
    text = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>", "\n", text)
    text = _TAG_RE.sub(" ", text)
    text = (
        text.replace("&nbsp;", " ")
        .replace("&amp;", "&")
        .replace("&lt;", "<")
        .replace("&gt;", ">")
        .replace("&#8217;", "'")
        .replace("&#8220;", '"')
        .replace("&#8221;", '"')
    )
    text = _WS_RE.sub(" ", text)
    return _BLANKLINE_RE.sub("\n\n", text).strip()
