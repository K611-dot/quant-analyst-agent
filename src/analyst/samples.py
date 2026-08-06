"""A bundled example memo.

`analyst demo` renders this. It exists so someone evaluating the repo can see
the actual output shape in one command with no credentials and no network —
without us pretending a canned artefact is a live run. It is labelled as an
example everywhere it surfaces, and the company is fictional.
"""

from __future__ import annotations

from datetime import UTC, datetime

from analyst.models import Citation, Finding, Memo, Stance

_TEN_K = Citation(
    label="FY2025 10-K, Items 1 & 1A",
    url="https://example.invalid/acme/10-K-2025.htm",
)
_EIGHT_K = Citation(
    label="8-K filed 2026-01-21, Items 2.02 & 7.01",
    url="https://example.invalid/acme/8-K-20260121.htm",
)
_TEN_Q = Citation(
    label="Q3 FY2025 10-Q",
    url="https://example.invalid/acme/10-Q-Q3-2025.htm",
)

SAMPLE_MEMO = Memo(
    ticker="ACME",
    company_name="Acme Robotics Inc.",
    generated_at=datetime(2026, 3, 1, 9, 30, tzinfo=UTC),
    stance=Stance.CAUTIOUS,
    thesis=(
        "Acme has compounded revenue at 18% and still trades on that record, but the "
        "growth is renting three customers' capital budgets on 90-day contracts. "
        "Backlog turned down before the guidance came out, and management withdrew "
        "the 2026 guide rather than reset it — which reads as not yet knowing where "
        "the floor is."
    ),
    findings=(
        Finding(
            claim="Revenue concentration is high and rising.",
            evidence=(
                "The three largest customers were 61% of FY2025 revenue, up from 54% in "
                "FY2024. Those contracts are generally cancellable on 90 days notice."
            ),
            citation=_TEN_K,
        ),
        Finding(
            claim="Gross margin compressed 360bps while revenue grew.",
            evidence=(
                "Gross margin was 41.2% in FY2025 against 44.8% in FY2024, attributed to "
                "component cost inflation and mix shift toward lower-margin installation "
                "services."
            ),
            citation=_TEN_K,
        ),
        Finding(
            claim="Backlog fell before the guidance was withdrawn.",
            evidence=(
                "Backlog was $268m at 2025 year-end against $301m a year earlier, an 11% "
                "decline, on slower second-half order intake."
            ),
            citation=_TEN_K,
        ),
        Finding(
            claim="Management withdrew FY2026 guidance rather than reset it.",
            evidence=(
                "Preliminary Q4 revenue of $104m came in below the $112-118m guided range, "
                "and the company withdrew full-year 2026 guidance pending an operational "
                "review."
            ),
            citation=_EIGHT_K,
        ),
        Finding(
            claim="Receivables quality deteriorated ahead of the miss.",
            evidence="Days sales outstanding rose to 74 days from 61 a year earlier.",
            citation=_TEN_Q,
        ),
    ),
    risks=(
        "Loss of any one of the top three customers would remove roughly a fifth of "
        "revenue on 90 days notice.",
        "$180m of senior notes mature in 2028 against $96.4m of cash and $38.1m of "
        "annual operating cash flow, so a prolonged order slowdown makes refinancing "
        "the binding constraint rather than a formality.",
        "Margin compression is partly mix-driven, so a recovery in installation "
        "volumes would not by itself restore FY2024 margins.",
    ),
    what_would_change_our_mind=(
        "FY2026 guidance reinstated with a backlog figure at or above $268m.",
        "Top-three customer concentration disclosed below 55% in the next 10-K.",
        "DSO back under 65 days for two consecutive quarters.",
    ),
    confidence=0.55,
)
