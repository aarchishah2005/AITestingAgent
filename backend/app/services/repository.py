import uuid
from datetime import UTC, datetime
from typing import Any

from motor.motor_asyncio import AsyncIOMotorDatabase


class ProjectRepository:
    """Thin Motor wrapper over the `projects` and `sessions` collections."""

    def __init__(self, db: AsyncIOMotorDatabase) -> None:
        self.projects = db["projects"]
        self.sessions = db["sessions"]

    async def insert_project(self, doc: dict[str, Any]) -> None:
        await self.projects.insert_one(doc)

    async def get_project(self, project_id: str) -> dict[str, Any] | None:
        return await self.projects.find_one({"_id": project_id})

    async def list_expired_ids(self, now: datetime) -> list[str]:
        cursor = self.projects.find(
            {"status": "ready", "expires_at": {"$lte": now}}, {"_id": 1}
        )
        return [d["_id"] async for d in cursor]

    async def mark_expired(self, project_id: str) -> None:
        await self.projects.update_one({"_id": project_id}, {"$set": {"status": "expired"}})

    async def create_session(self, project_id: str) -> str:
        session_id = uuid.uuid4().hex
        now = datetime.now(UTC)
        await self.sessions.insert_one(
            {
                "_id": session_id,
                "project_id": project_id,
                "state": "uploaded",
                "selected_functionality": None,
                "created_at": now,
                "updated_at": now,
            }
        )
        return session_id