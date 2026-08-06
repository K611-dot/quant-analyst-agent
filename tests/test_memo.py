"""Memo rendering and cache behaviour."""

from __future__ import annotations

import time
from datetime import UTC, datetime
from pathlib import Path

from analyst.cache import DiskCache, NullCache
from analyst.memo import DISCLAIMER, render_markdown
from analyst.models import Citation, Finding, Memo, Stance

MEMO = Memo(
    ticker="ACME",
    company_name="Acme Robotics Inc.",
    generated_at=datetime(2026, 3, 1, 9, 30, tzinfo=UTC),
    stance=Stance.CAUTIOUS,
    thesis="Concentration risk outweighs the growth record.",
    findings=(
        Finding(
            claim="Revenue is concentrated in three customers.",
            evidence="Top three were 61% of FY2025 revenue, up from 54%.",
            citation=Citation(label="FY2025 10-K, Item 1", url="https://example.invalid/10k"),
        ),
    ),
    risks=("Contracts cancel on 90 days notice.",),
    what_would_change_our_mind=("Reinstated guidance with backlog growth.",),
    confidence=0.55,
)


def test_markdown_leads_with_the_answer() -> None:
    out = render_markdown(MEMO)
    head = out.split("## Findings")[0]

    assert out.startswith("# Acme Robotics Inc. (ACME)")
    assert "Cautious" in head
    assert "55%" in head
    assert "Concentration risk outweighs" in head


def test_every_finding_renders_a_clickable_source() -> None:
    out = render_markdown(MEMO)

    assert "[FY2025 10-K, Item 1](https://example.invalid/10k)" in out


def test_disclaimer_is_always_present() -> None:
    """This output looks like equity research. It must never be mistaken for advice."""
    assert DISCLAIMER in render_markdown(MEMO)


def test_empty_sections_render_a_placeholder_not_a_blank_heading() -> None:
    bare = MEMO.model_copy(update={"risks": (), "what_would_change_our_mind": ()})
    out = render_markdown(bare)

    assert "- None identified." in out
    assert "- Not specified." in out


# -- cache ----------------------------------------------------------------


def test_cache_round_trips(tmp_path: Path) -> None:
    cache = DiskCache(tmp_path)
    cache.set("k", {"a": 1})

    assert cache.get("k") == {"a": 1}


def test_expired_entries_are_misses(tmp_path: Path) -> None:
    cache = DiskCache(tmp_path, ttl_seconds=0.01)
    cache.set("k", "v")
    time.sleep(0.02)

    assert cache.get("k") is None


def test_corrupt_entry_is_a_miss_not_a_crash(tmp_path: Path) -> None:
    cache = DiskCache(tmp_path)
    cache.set("k", "v")
    next(tmp_path.glob("*.json")).write_text("{ truncated", encoding="utf-8")

    assert cache.get("k") is None


def test_null_cache_never_stores(tmp_path: Path) -> None:
    cache = NullCache()
    cache.set("k", "v")

    assert cache.get("k") is None
