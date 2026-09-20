from anthropic import Anthropic, APIError

from app.config import settings

_client: Anthropic | None = None


def get_client() -> Anthropic:
    global _client
    if _client is None:
        if not settings.ANTHROPIC_API_KEY:
            raise RuntimeError(
                "ANTHROPIC_API_KEY is not set. Set it in the environment or .env to run a real agent tick."
            )
        _client = Anthropic(api_key=settings.ANTHROPIC_API_KEY)
    return _client


def create_message(system: str, messages: list, tools: list, max_tokens: int = 1500, tool_choice: dict | None = None):
    client = get_client()
    kwargs = {"model": settings.CLAUDE_MODEL, "max_tokens": max_tokens, "system": system, "messages": messages, "tools": tools}
    if tool_choice is not None:
        kwargs["tool_choice"] = tool_choice
    try:
        return client.messages.create(**kwargs)
    except APIError as exc:
        # Callers only catch RuntimeError so a missing/invalid key, no
        # credits, a rate limit, etc. all surface as the app's existing
        # graceful error banner instead of an unhandled 500.
        raise RuntimeError(f"Claude API call failed: {exc}") from exc
