from . import mock, ollama, openai

PROVIDERS = {
    "openai": openai,
    "openai_compatible": openai,
    "ollama": ollama,
    "mock": mock,
}

__all__ = ["PROVIDERS"]
