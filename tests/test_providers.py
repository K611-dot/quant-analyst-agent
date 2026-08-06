"""Provider parsing and failure handling.

Real feeds are messy in specific, repeatable ways — truncated parallel arrays
from EDGAR, blank volume on halted sessions, naive timestamps in RSS. Each of
those has a test, because each of them has silently corrupted a memo at some
point during development.
"""

from __future__ import annotations

from datetime import date

import httpx
import pytest
import respx

from analyst.cache import NullCache
from analyst.models import Company
from analyst.providers.base import ProviderError, TickerNotFoundError
from analyst.providers.edgar import EdgarProvider, _html_to_text
from analyst.providers.news import GoogleNewsProvider, _parse_rss
from analyst.providers.prices import StooqPriceProvider, _parse_csv

COMPANY = Company(ticker="ACME", cik="0000000001", name="Acme Robotics Inc.")

TICKER_INDEX = {
    "0": {"cik_str": 1, "ticker": "ACME", "title": "Acme Robotics Inc."},
    "1": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."},
}

SUBMISSIONS = {
    "filings": {
        "recent": {
            "form": ["10-K", "4", "8-K", "S-8"],
            "accessionNumber": [
                "0000000001-26-000004",
                "0000000001-26-000003",
                "0000000001-26-000002",
                "0000000001-26-000001",
            ],
            "filingDate": ["2026-02-14", "2026-02-01", "2026-01-21", "2026-01-05"],
            "primaryDocument": ["a.htm", "b.htm", "c.htm", "d.htm"],
            "items": ["", "", "2.02,7.01", ""],
        }
    }
}


@pytest.fixture
def client() -> httpx.Client:
    return httpx.Client(base_url="", timeout=5.0)


@respx.mock
def test_resolve_maps_ticker_to_padded_cik(client: httpx.Client) -> None:
    respx.get("https://www.sec.gov/files/company_tickers.json").mock(
        return_value=httpx.Response(200, json=TICKER_INDEX)
    )
    company = EdgarProvider(client, NullCache()).resolve("acme")

    assert company.cik == "0000000001"
    assert company.name == "Acme Robotics Inc."


@respx.mock
def test_unknown_ticker_raises_a_typed_error(client: httpx.Client) -> None:
    respx.get("https://www.sec.gov/files/company_tickers.json").mock(
        return_value=httpx.Response(200, json=TICKER_INDEX)
    )
    with pytest.raises(TickerNotFoundError):
        EdgarProvider(client, NullCache()).resolve("NOSUCH")


@respx.mock
def test_filings_drops_immaterial_forms_and_builds_archive_urls(client: httpx.Client) -> None:
    respx.get("https://data.sec.gov/submissions/CIK0000000001.json").mock(
        return_value=httpx.Response(200, json=SUBMISSIONS)
    )
    filings = EdgarProvider(client, NullCache()).filings(COMPANY)

    # Form 4 (ownership) and S-8 (employee plan) carry no thesis signal.
    assert [f.form for f in filings] == ["10-K", "8-K"]
    assert filings[0].filed_at == date(2026, 2, 14)
    assert filings[1].items == "2.02,7.01"
    assert filings[0].url == ("https://www.sec.gov/Archives/edgar/data/1/000000000126000004/a.htm")


@respx.mock
def test_truncated_parallel_arrays_do_not_crash(client: httpx.Client) -> None:
    """EDGAR occasionally returns arrays of differing length. Stop, don't raise."""
    payload = {
        "filings": {
            "recent": {
                "form": ["10-K", "10-Q", "8-K"],
                "accessionNumber": ["0000000001-26-000004"],
                "filingDate": ["2026-02-14"],
                "primaryDocument": ["a.htm"],
                "items": [""],
            }
        }
    }
    respx.get("https://data.sec.gov/submissions/CIK0000000001.json").mock(
        return_value=httpx.Response(200, json=payload)
    )
    filings = EdgarProvider(client, NullCache()).filings(COMPANY)

    assert len(filings) == 1


@respx.mock
def test_http_failure_surfaces_as_provider_error(client: httpx.Client) -> None:
    respx.get("https://data.sec.gov/submissions/CIK0000000001.json").mock(
        return_value=httpx.Response(503)
    )
    with pytest.raises(ProviderError):
        EdgarProvider(client, NullCache()).filings(COMPANY)


def test_html_to_text_strips_markup_and_scripts() -> None:
    html = (
        "<html><head><style>.x{color:red}</style><script>var a=1;</script></head>"
        "<body><p>Revenue was <b>$412.6</b>&nbsp;million.</p>"
        "<p>Margin&#8217;s down.</p></body></html>"
    )
    text = _html_to_text(html)

    assert "var a=1" not in text
    assert "color:red" not in text
    assert "$412.6 million" in text
    assert "Margin's down" in text


def test_filing_text_marks_truncation(client: httpx.Client) -> None:
    """The model must be told when it is reading a fragment, or it will over-claim."""
    from analyst.models import Filing

    filing = Filing(
        form="10-K",
        filed_at=date(2026, 2, 14),
        accession="0000000001-26-000004",
        primary_document="a.htm",
        url="https://www.sec.gov/Archives/edgar/data/1/x/a.htm",
    )
    with respx.mock:
        respx.get(filing.url).mock(return_value=httpx.Response(200, text="word " * 5_000))
        text = EdgarProvider(client, NullCache()).filing_text(filing, max_chars=200)

    assert text.endswith("[...truncated...]")


# -- prices ---------------------------------------------------------------


def test_price_csv_skips_rows_with_blank_numeric_fields() -> None:
    raw = (
        "Date,Open,High,Low,Close,Volume\n"
        "2026-01-05,10,11,9,10.5,1000\n"
        "2026-01-06,,,,,\n"  # halted session
        "2026-01-07,11,12,10,11.25,2000\n"
    )
    points = _parse_csv(raw)

    assert [p.on for p in points] == [date(2026, 1, 5), date(2026, 1, 7)]
    assert points[-1].close == 11.25


def test_price_series_returns_none_when_lookback_exceeds_history() -> None:
    raw = "Date,Open,High,Low,Close,Volume\n2026-01-05,10,11,9,10.5,1000\n"
    with respx.mock:
        respx.get("https://stooq.com/q/d/l/").mock(return_value=httpx.Response(200, text=raw))
        series = StooqPriceProvider(httpx.Client(), NullCache()).prices(COMPANY)

    assert series.pct_change(21) is None
    assert series.latest is not None
    assert series.latest.close == 10.5


def test_unknown_symbol_returns_200_with_junk_body() -> None:
    """Stooq answers unknown tickers with a 200, so status alone is not enough."""
    with respx.mock:
        respx.get("https://stooq.com/q/d/l/").mock(
            return_value=httpx.Response(200, text="No data\n")
        )
        with pytest.raises(ProviderError, match="no daily series"):
            StooqPriceProvider(httpx.Client(), NullCache()).prices(COMPANY)


# -- news -----------------------------------------------------------------

RSS = """<?xml version="1.0"?>
<rss version="2.0"><channel>
  <item>
    <title>Acme pulls guidance</title>
    <link>https://example.invalid/a</link>
    <pubDate>Wed, 21 Jan 2026 13:05:00 GMT</pubDate>
    <source>Reuters</source>
  </item>
  <item>
    <title>Older story</title>
    <link>https://example.invalid/b</link>
    <pubDate>Tue, 09 Dec 2025 08:30:00 GMT</pubDate>
    <source>Bloomberg</source>
  </item>
  <item>
    <title>No link, should be dropped</title>
    <pubDate>Mon, 01 Dec 2025 08:30:00 GMT</pubDate>
  </item>
</channel></rss>"""


def test_rss_parses_sorts_newest_first_and_drops_linkless_items() -> None:
    items = _parse_rss(RSS)

    assert len(items) == 2
    assert items[0].headline == "Acme pulls guidance"
    assert items[0].source == "Reuters"


def test_rss_items_always_get_an_aware_timestamp() -> None:
    """Naive datetimes are legal in RFC 822 and would make sorting raise."""
    feed = RSS.replace("Wed, 21 Jan 2026 13:05:00 GMT", "not a date")
    items = _parse_rss(feed)

    assert all(item.published_at.tzinfo is not None for item in items)


def test_malformed_feed_raises_provider_error() -> None:
    with pytest.raises(ProviderError, match="Malformed RSS"):
        _parse_rss("<rss><channel><item>")


@respx.mock
def test_news_query_quotes_the_registrant_name() -> None:
    """Bare tickers collide across exchanges; the quoted legal name does not."""
    route = respx.get("https://news.google.com/rss/search").mock(
        return_value=httpx.Response(200, text=RSS)
    )
    GoogleNewsProvider(httpx.Client(), NullCache()).news(COMPANY)

    assert '"Acme Robotics Inc."' in route.calls[0].request.url.params["q"]
