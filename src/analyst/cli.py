"""Command line interface."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.markdown import Markdown
from rich.table import Table

from analyst import __version__
from analyst.agent import AgentError, ResearchAgent, RunReport
from analyst.config import ConfigError, Settings
from analyst.llm.client import ClaudeClient, RefusalError
from analyst.memo import render_markdown
from analyst.providers import FixtureProvider, LiveProvider, ProviderError, ResearchProvider
from analyst.samples import SAMPLE_MEMO

app = typer.Typer(
    add_completion=False,
    help="Turn a ticker into a sourced investment memo.",
    no_args_is_help=True,
)
console = Console()
err_console = Console(stderr=True)


@app.command()
def memo(
    ticker: Annotated[str, typer.Argument(help="Ticker symbol, e.g. AAPL.")],
    offline: Annotated[
        bool,
        typer.Option(
            "--offline",
            help=(
                "Read from bundled fixture data instead of the network. "
                "Still calls the model, so an API key is required."
            ),
        ),
    ] = False,
    out: Annotated[
        Path | None,
        typer.Option("--out", "-o", help="Write the memo to this path instead of stdout."),
    ] = None,
    json_out: Annotated[
        Path | None,
        typer.Option("--json", help="Also write the structured memo as JSON."),
    ] = None,
    no_cache: Annotated[
        bool, typer.Option("--no-cache", help="Bypass the disk cache for this run.")
    ] = False,
    quiet: Annotated[bool, typer.Option("--quiet", "-q", help="Suppress the run summary.")] = False,
) -> None:
    """Research TICKER and write an investment memo."""
    settings = Settings.from_env()

    try:
        if offline:
            report = _run(FixtureProvider(), settings, ticker)
        else:
            with LiveProvider(settings, use_cache=not no_cache) as provider:
                report = _run(provider, settings, ticker)
    except ConfigError as exc:
        err_console.print(f"[red]Configuration problem:[/red] {exc}")
        raise typer.Exit(code=2) from exc
    except ProviderError as exc:
        err_console.print(f"[red]Data source problem:[/red] {exc}")
        raise typer.Exit(code=3) from exc
    except RefusalError as exc:
        err_console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=4) from exc
    except AgentError as exc:
        err_console.print(f"[red]Agent failed:[/red] {exc}")
        raise typer.Exit(code=5) from exc

    markdown = render_markdown(report.memo)

    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(markdown, encoding="utf-8")
        console.print(f"[green]Memo written to[/green] {out}")
    else:
        # Rich renders Markdown nicely in a TTY; piping should get raw text.
        if sys.stdout.isatty():
            console.print(Markdown(markdown))
        else:
            sys.stdout.write(markdown)

    if json_out is not None:
        json_out.parent.mkdir(parents=True, exist_ok=True)
        json_out.write_text(report.memo.model_dump_json(indent=2), encoding="utf-8")
        console.print(f"[green]JSON written to[/green] {json_out}")

    if not quiet:
        _print_summary(report)


@app.command()
def demo() -> None:
    """Render a bundled example memo. No API key, no network, no model call.

    This shows the output shape only. It is a stored artefact, not a live run —
    use `memo TICKER` for that.
    """
    err_console.print(
        "[yellow]Example output only.[/yellow] Rendered from a stored memo for a "
        "fictional company; nothing was researched.\n"
    )
    markdown = render_markdown(SAMPLE_MEMO)
    if sys.stdout.isatty():
        console.print(Markdown(markdown))
    else:
        sys.stdout.write(markdown)


@app.command()
def version() -> None:
    """Print the installed version."""
    console.print(__version__)


def _run(provider: ResearchProvider, settings: Settings, ticker: str) -> RunReport:
    client = ClaudeClient(settings)
    agent = ResearchAgent(client, provider, max_turns=settings.max_agent_turns)
    return agent.run(ticker)


def _print_summary(report: RunReport) -> None:
    table = Table(title="Run summary", show_header=False, box=None, pad_edge=False)
    table.add_row("Research turns", str(report.research_turns))
    table.add_row("Tool calls", ", ".join(report.tool_calls) or "none")
    table.add_row("Findings", str(len(report.memo.findings)))
    table.add_row(
        "Tokens",
        f"{report.usage.input_tokens:,} in / {report.usage.output_tokens:,} out "
        f"({report.usage.cache_read_input_tokens:,} cached)",
    )
    err_console.print(table)


if __name__ == "__main__":  # pragma: no cover
    app()
