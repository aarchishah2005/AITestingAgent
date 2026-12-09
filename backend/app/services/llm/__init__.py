from functools import lru_cache

from motor.motor_asyncio import AsyncIOMotorDatabase

from app.core.config import Settings
from app.services.llm.backend import GeminiBackend, LLMConfigError, LLMError, LLMOutputError
from app.services.llm.cache import LLMCacheRepository
from app.services.llm.service import LLMResponse, LLMService, StructuredResponse


@lru_cache(maxsize=4)
def _gemini(api_key: str, model: str, budget: int | None) -> GeminiBackend:
    return GeminiBackend(api_key, model, budget)


def build_llm_service(settings: Settings, db: AsyncIOMotorDatabase) -> LLMService:
    """Without GEMINI_API_KEY the service has no backend: cache hits still work, misses raise LLMConfigError."""
    backend = (
        _gemini(settings.gemini_api_key, settings.gemini_model, settings.gemini_thinking_budget)
        if settings.gemini_api_key
        else None
    )
    return LLMService(backend, LLMCacheRepository(db, settings.llm_cache_ttl_seconds), settings)


__all__ = [
    "LLMConfigError", "LLMError", "LLMOutputError", "LLMResponse", "LLMService",
    "StructuredResponse", "build_llm_service",
]