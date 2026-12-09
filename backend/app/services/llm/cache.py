from datetime import UTC, datetime, timedelta
from typing import Any

from motor.motor_asyncio import AsyncIOMotorDatabase


class LLMCacheRepository:
    """`llm_cache` collection: _id = sha256 cache key, TTL on expires_at."""

    _ttl_ready = False

    def __init__(self, db: AsyncIOMotorDatabase, ttl_seconds: int) -> None:
        self.col = db["llm_cache"]
        self.ttl_seconds = ttl_seconds

    async def get(self, key: str) -> dict[str, Any] | None:
        return await self.col.find_one({"_id": key})

    async def put(self, key: str, doc: dict[str, Any]) -> None:
        if not LLMCacheRepository._ttl_ready:
            await self.col.create_index("expires_at", expireAfterSeconds=0)
            LLMCacheRepository._ttl_ready = True
        now = datetime.now(UTC)
        await self.col.replace_one(
            {"_id": key},
            {**doc, "_id": key, "created_at": now, "expires_at": now + timedelta(seconds=self.ttl_seconds)},
            upsert=True,
        )