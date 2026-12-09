from datetime import UTC, datetime
from typing import Any

from motor.motor_asyncio import AsyncIOMotorDatabase


class CodeMapRepository:
    """`codemaps` collection: one document per project (_id = projectId).

    Lists (not path-keyed dicts) are used inside the CodeMap because file paths contain dots.
    """

    _ttl_ready = False

    def __init__(self, db: AsyncIOMotorDatabase) -> None:
        self.col = db["codemaps"]

    async def _ensure_ttl(self) -> None:
        if not CodeMapRepository._ttl_ready:
            await self.col.create_index("expires_at", expireAfterSeconds=0)
            CodeMapRepository._ttl_ready = True

    async def save(self, project_id: str, codemap: dict[str, Any], expires_at: datetime) -> None:
        await self._ensure_ttl()
        await self.col.replace_one(
            {"_id": project_id},
            {
                "_id": project_id,
                "fingerprint": codemap["fingerprint"],
                "stats": codemap["stats"],
                "warning_count": len(codemap.get("warnings", [])),
                "codemap": codemap,
                "expires_at": expires_at,
                "updated_at": datetime.now(UTC),
            },
            upsert=True,
        )

    async def get(self, project_id: str) -> dict[str, Any] | None:
        return await self.col.find_one({"_id": project_id})