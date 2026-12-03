"""Compatibility entry point for the shared OpenRouter client."""


def generate(
    system_prompt: str,
    user_prompt: str,
    model: str | None = None,
    temperature: float = 0.7,
    max_tokens: int = 4096,
) -> str:
    """Generate a response using the pipeline's configured OpenRouter client."""
    from pipeline.api_resilience import _call_openrouter

    return _call_openrouter(
        system_prompt,
        user_prompt,
        model or "openai/gpt-oss-120b",
        temperature,
        max_tokens=max_tokens,
    )
