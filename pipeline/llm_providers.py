"""LLM provider model mappings and safe defaults."""

NVIDIA_MODELS = {
    "openai/gpt-oss-120b": "nvidia/nemotron-3.5-bolt-e4b",
    "llama-3.3-70b": "nvidia/nemotron-3.5-bolt-e4b",
    "llama-3.1-8b": "nvidia/nemotron-3.5-bolt-e4b",
    "llama-3.1-70b": "nvidia/nemotron-3.5-bolt-e4b",
}

NVIDIA_FALLBACK = [
    "nvidia/nemotron-3.5-bolt-e4b",
    "nvidia/ising-calibration-1.5-31b",
    "poolside/laguna-xs-2.1",
]

DEFAULT_NVIDIA_MODEL = NVIDIA_FALLBACK[0]

DEFAULT_OPENROUTER_MODEL = "openai/gpt-oss-120b"
OPENROUTER_MODELS = {
    "openai/gpt-oss-120b": DEFAULT_OPENROUTER_MODEL,
    "gemini-3.5-flash-lite": DEFAULT_OPENROUTER_MODEL,
    "gemini-3.5-flash": DEFAULT_OPENROUTER_MODEL,
}


def get_nvidia_model(model_name: str) -> str:
    """Map an internal alias or preserve a full NVIDIA model ID."""
    if model_name in NVIDIA_MODELS:
        return NVIDIA_MODELS[model_name]
    if model_name.startswith(("meta/", "mistralai/", "google/", "nvidia/")):
        return model_name
    return DEFAULT_NVIDIA_MODEL


def get_openrouter_model(model_name: str) -> str:
    """Resolve internal model names to an OpenRouter model slug."""
    if model_name in OPENROUTER_MODELS:
        return OPENROUTER_MODELS[model_name]
    return model_name if "/" in model_name else DEFAULT_OPENROUTER_MODEL
