"""Runtime configuration, resolved from the environment with sane defaults."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from platformdirs import user_cache_dir

DEFAULT_MODEL = "claude-opus-5"
DEFAULT_EFFORT = "high"

# SEC blocks requests without a descriptive User-Agent. This fallback keeps the
# offline/test paths working; live runs should set ANALYST_SEC_USER_AGENT.
FALLBACK_SEC_USER_AGENT = "quant-analyst-agent (contact: set ANALYST_SEC_USER_AGENT)"


class ConfigError(RuntimeError):
    """Raised when the environment is missing something a live run needs."""


@dataclass(frozen=True, slots=True)
class Settings:
    """Everything the agent needs to know about its environment."""

    api_key: str | None
    model: str
    effort: str
    sec_user_agent: str
    cache_dir: Path
    http_timeout: float
    max_agent_turns: int

    @classmethod
    def from_env(cls) -> Settings:
        cache_env = os.getenv("ANALYST_CACHE_DIR")
        cache_dir = Path(cache_env) if cache_env else Path(user_cache_dir("quant-analyst-agent"))
        return cls(
            api_key=os.getenv("ANTHROPIC_API_KEY") or None,
            model=os.getenv("ANALYST_MODEL", DEFAULT_MODEL),
            effort=os.getenv("ANALYST_EFFORT", DEFAULT_EFFORT),
            sec_user_agent=os.getenv("ANALYST_SEC_USER_AGENT", FALLBACK_SEC_USER_AGENT),
            cache_dir=cache_dir,
            http_timeout=float(os.getenv("ANALYST_HTTP_TIMEOUT", "20")),
            max_agent_turns=int(os.getenv("ANALYST_MAX_TURNS", "12")),
        )

    def require_api_key(self) -> str:
        """Return the API key, or explain precisely what is missing."""
        if not self.api_key:
            raise ConfigError(
                "ANTHROPIC_API_KEY is not set. Export it, put it in a .env file "
                "(see .env.example), or run with --offline to use bundled fixtures."
            )
        return self.api_key
