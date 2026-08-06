"""JSON schema the synthesis call is constrained to.

Structured outputs guarantee the shape, not the truth. Pydantic still validates
on the way in — the schema cannot express `0 <= confidence <= 1`, and a model
that returns 1.4 should fail loudly rather than render a memo claiming 140%
confidence.
"""

from __future__ import annotations

from typing import Any

CITATION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "label": {
            "type": "string",
            "description": "How a reader would refer to the source, e.g. 'FY2025 10-K, Item 7'.",
        },
        "url": {
            "type": "string",
            "description": "The exact URL supplied in the research context. Never invent one.",
        },
    },
    "required": ["label", "url"],
    "additionalProperties": False,
}

FINDING_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "claim": {
            "type": "string",
            "description": "One sentence. What is true about this company.",
        },
        "evidence": {
            "type": "string",
            "description": (
                "The specific figure, quote, or disclosure supporting the claim. "
                "Include numbers where the source gives numbers."
            ),
        },
        "citation": CITATION_SCHEMA,
    },
    "required": ["claim", "evidence", "citation"],
    "additionalProperties": False,
}

MEMO_SCHEMA: dict[str, Any] = {
    "type": "json_schema",
    "schema": {
        "type": "object",
        "properties": {
            "stance": {
                "type": "string",
                "enum": ["constructive", "neutral", "cautious"],
                "description": (
                    "Directional read on the business, not a price target and not "
                    "investment advice."
                ),
            },
            "thesis": {
                "type": "string",
                "description": "Two to four sentences a portfolio manager could read aloud.",
            },
            "findings": {
                "type": "array",
                "items": FINDING_SCHEMA,
                "description": "Three to six findings, each independently sourced.",
            },
            "risks": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Concrete, company-specific risks. No boilerplate.",
            },
            "what_would_change_our_mind": {
                "type": "array",
                "items": {"type": "string"},
                "description": (
                    "Observable events that would flip the stance. Each must be "
                    "something a reader could actually check later."
                ),
            },
            "confidence": {
                "type": "number",
                "description": (
                    "0 to 1. Reflects evidence quality and coverage, not conviction. "
                    "Thin or stale sources mean a low number."
                ),
            },
        },
        "required": [
            "stance",
            "thesis",
            "findings",
            "risks",
            "what_would_change_our_mind",
            "confidence",
        ],
        "additionalProperties": False,
    },
}
