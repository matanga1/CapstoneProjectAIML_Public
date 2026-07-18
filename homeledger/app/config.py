import os

from dotenv import load_dotenv

load_dotenv()


class Settings:
    DATABASE_URL = os.environ.get("DATABASE_URL", "sqlite:///./data/homeledger.db")
    ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY")
    CLAUDE_MODEL = os.environ.get("CLAUDE_MODEL", "claude-sonnet-5")
    MAX_AGENT_ITERATIONS = int(os.environ.get("MAX_AGENT_ITERATIONS", "4"))
    # A/B lever for the Coverage agent's gap-finding vs. savings behavior --
    # "both" | "gap_only" | "savings_only". Applies to any home whose own
    # Home.coverage_mode is unset (None), so abandoning one arm later is
    # flipping this one setting, not a code change. See "Running the A/B"
    # in README.md.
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


settings = Settings()
