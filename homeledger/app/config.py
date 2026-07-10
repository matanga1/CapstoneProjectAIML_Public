import os

from dotenv import load_dotenv

load_dotenv()


class Settings:
    DATABASE_URL = os.environ.get("DATABASE_URL", "sqlite:///./data/homeledger.db")
    ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY")
    CLAUDE_MODEL = os.environ.get("CLAUDE_MODEL", "claude-sonnet-5")
    MAX_AGENT_ITERATIONS = int(os.environ.get("MAX_AGENT_ITERATIONS", "4"))
    # Signs the session cookie (Starlette SessionMiddleware). This is a
    # lightweight, passwordless session -- clearing cookies loses access.
    # Not production-ready; set a real secret via env before any real deploy.
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-secret-key")


settings = Settings()
