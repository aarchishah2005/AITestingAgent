from datetime import UTC, datetime
from typing import Any

from motor.motor_asyncio import AsyncIOMotorDatabase


class FeatureRepository:
    """`features` collection: one document per project (_id = projectId), TTL with the workspace."""

    _ttl_ready = False

    def __init__(self, db: AsyncIOMotorDatabase) -> None:
        self.col = db["features"]

    async def save(self, project_id: str, response: dict[str, Any], expires_at: datetime) -> None:
        if not FeatureRepository._ttl_ready:
            await self.col.create_index("expires_at", expireAfterSeconds=0)
            FeatureRepository._ttl_ready = True
        await self.col.replace_one(
            {"_id": project_id},
            {
                "_id": project_id,
                "fingerprint": response["fingerprint"],
                "response": response,
                "expires_at": expires_at,
                "updated_at": datetime.now(UTC),
            },
            upsert=True,
        )

    async def get(self, project_id: str) -> dict[str, Any] | None:
        return await self.col.find_one({"_id": project_id})