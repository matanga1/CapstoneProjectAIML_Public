import os

from dotenv import load_dotenv

load_dotenv()


def _positive_int_env(name: str, default: int) -> int:
    try:
        value = int(os.environ.get(name, ""))
    except ValueError:
        return default
    return value if value >= 1 else default


class Settings:
    DATABASE_URL = os.environ.get("DATABASE_URL", "sqlite:///./data/homeledger.db")
    ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY")
    CLAUDE_MODEL = os.environ.get("CLAUDE_MODEL", "claude-sonnet-5")
    MAX_AGENT_ITERATIONS = int(os.environ.get("MAX_AGENT_ITERATIONS", "4"))
    # Rate limit on /tick, the one route that makes four real, billed Claude
    # API calls back to back. A low default keeps the demo responsive to
    # repeated clicking without feeling throttled; raise this substantially
    # (e.g. 60-300) before any real deploy where ticks aren't admin-driven,
    # since this is the main lever against runaway API cost from one home.
    MIN_TICK_INTERVAL_SECONDS = int(os.environ.get("MIN_TICK_INTERVAL_SECONDS", "5"))
    # A/B lever for the Coverage agent's gap-finding vs. savings behavior --
    # "both" | "gap_only" | "savings_only". Applies to any home whose own
    # Home.coverage_mode is unset (None), so abandoning one arm later is
    # flipping this one setting, not a code change. See "Running the A/B"
    # in docs/architecture.md.
    COVERAGE_MODE_DEFAULT = os.environ.get("COVERAGE_MODE_DEFAULT", "both")
    # Which quote source the Coverage agent's get_market_quotes tool hits --
    # "open_market" (other carriers) | "carrier_catalog" (the policy's own
    # carrier's repricing/retention offers). The tool's name and schema stay
    # identical either way; only the handler swaps.
    QUOTE_SOURCE = os.environ.get("QUOTE_SOURCE", "open_market")
    # Signs the session cookie (Starlette SessionMiddleware). This is a
    # lightweight, passwordless session -- clearing cookies loses access.
    # Not production-ready; set a real secret via env before any real deploy.
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-secret-key")
    # Shared secret for POST /internal/tick-all (the daily-cron endpoint --
    # see .github/workflows/daily-tick.yml and docs/production-notes.md). None by default, which makes that route refuse every
    # request rather than silently accepting an unauthenticated call that
    # triggers real, billed API calls for every home.
    INTERNAL_CRON_SECRET = os.environ.get("INTERNAL_CRON_SECRET")
    # Cost guards for POST /internal/tick-all, since every home it ticks makes
    # real, billed agent calls and anyone can create a home on a public demo.
    # Only homes created or opened in the last TICK_ALL_ACTIVE_DAYS days are
    # ticked, and at most TICK_ALL_MAX_HOMES per run (most recently active
    # first). A value that isn't a positive whole number falls back to the
    # default rather than silently disabling the guard.
    TICK_ALL_MAX_HOMES = _positive_int_env("TICK_ALL_MAX_HOMES", 25)
    TICK_ALL_ACTIVE_DAYS = _positive_int_env("TICK_ALL_ACTIVE_DAYS", 14)
    # Sample homes are throwaway and cost more per tick, so they get a
    # shorter window. The seeded demo home is always ticked.
    TICK_ALL_SAMPLE_ACTIVE_DAYS = _positive_int_env("TICK_ALL_SAMPLE_ACTIVE_DAYS", 3)


settings = Settings()
