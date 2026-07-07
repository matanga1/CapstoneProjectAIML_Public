from anthropic import Anthropic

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


def create_message(system: str, messages: list, tools: list, max_tokens: int = 1500):
    client = get_client()
    return client.messages.create(
        model=settings.CLAUDE_MODEL,
        max_tokens=max_tokens,
        system=system,
        messages=messages,
        tools=tools,
    )
