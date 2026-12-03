"""LLM provider model mappings and safe defaults."""

NVIDIA_MODELS = {
    # Internal aliases -> a real NVIDIA NIM model id. These were previously mapped to
    # invented names (nvidia/nemotron-3.5-bolt-e4b, poolside/laguna-xs-2.1) that do not
    # exist in the NIM catalogue, so every NVIDIA call 404'd and the provider was dead.
    "openai/gpt-oss-120b": "meta/llama-3.3-70b-instruct",
    "llama-3.3-70b": "meta/llama-3.3-70b-instruct",
    "llama-3.1-8b": "meta/llama-3.1-8b-instruct",
    "llama-3.1-70b": "meta/llama-3.1-70b-instruct",
}

# Verified against build.nvidia.com. Tried in order when a model is unavailable to
# this key, because a 404 is per-key and does not mean the key is dead.
NVIDIA_FALLBACK = [
    "meta/llama-3.3-70b-instruct",
    "nvidia/llama-3.1-nemotron-70b-instruct",
    "mistralai/mistral-large-2-instruct",
    "qwen/qwen2.5-coder-32b-instruct",
]

DEFAULT_NVIDIA_MODEL = NVIDIA_FALLBACK[0]

DEFAULT_OPENROUTER_MODEL = "openai/gpt-oss-120b"
OPENROUTER_MODELS = {
    "openai/gpt-oss-120b": DEFAULT_OPENROUTER_MODEL,
    "gemini-2.5-flash": DEFAULT_OPENROUTER_MODEL,
    "gemini-2.0-flash": DEFAULT_OPENROUTER_MODEL,
}


def get_nvidia_model(model_name: str) -> str:
    """Map an internal alias or preserve a full NVIDIA model ID.

    Any namespaced id is preserved: NIM serves far more vendors than the handful this
    module used to hardcode, and silently swapping a valid id such as
    deepseek-ai/deepseek-r1 for the default made NVIDIA_MODEL look like it was ignored.
    """
    if model_name in NVIDIA_MODELS:
        return NVIDIA_MODELS[model_name]
    if "/" in model_name:
        return model_name
    return DEFAULT_NVIDIA_MODEL


def get_openrouter_model(model_name: str) -> str:
    """Resolve internal model names to an OpenRouter model slug."""
    if model_name in OPENROUTER_MODELS:
        return OPENROUTER_MODELS[model_name]
    return model_name if "/" in model_name else DEFAULT_OPENROUTER_MODEL
