"""CLI surface.

The exit codes matter: this is meant to compose in a pipeline, so a data-source
outage and a model refusal must be distinguishable without parsing stderr.
"""

from __future__ import annotations

import pytest
from typer.testing import CliRunner

from analyst.cli import app
from analyst.samples import SAMPLE_MEMO

runner = CliRunner()


def test_demo_runs_with_no_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    """The headline claim in the README. If this needs a key, the README lies."""
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    result = runner.invoke(app, ["demo"])

    assert result.exit_code == 0
    assert "Acme Robotics Inc." in result.stdout
    assert "Source:" in result.stdout


def test_demo_output_is_labelled_as_an_example() -> None:
    """A stored artefact must never read as a live run."""
    result = runner.invoke(app, ["demo"])

    assert "Example output only" in result.output
    assert "not investment advice" in result.stdout


def test_missing_api_key_exits_with_the_config_code(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    result = runner.invoke(app, ["memo", "ACME", "--offline"])

    assert result.exit_code == 2
    assert "ANTHROPIC_API_KEY" in result.output


def test_unknown_offline_ticker_exits_with_the_data_source_code(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    result = runner.invoke(app, ["memo", "NOSUCH", "--offline"])

    assert result.exit_code == 3
    # Rich hard-wraps console output, so compare on collapsed whitespace.
    assert "Offline mode only knows ACME." in " ".join(result.output.split())


def test_version_prints_the_package_version() -> None:
    result = runner.invoke(app, ["version"])

    assert result.exit_code == 0
    assert result.stdout.strip()


def test_sample_memo_is_internally_consistent() -> None:
    """Every citation in the sample must resolve to a labelled source."""
    for finding in SAMPLE_MEMO.findings:
        assert finding.citation.url.startswith("http")
        assert finding.citation.label
    assert 0.0 <= SAMPLE_MEMO.confidence <= 1.0
    assert SAMPLE_MEMO.risks and SAMPLE_MEMO.what_would_change_our_mind
