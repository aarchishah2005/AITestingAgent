from datetime import UTC, datetime
from typing import Any

from motor.motor_asyncio import AsyncIOMotorDatabase


class UmlRepository:
    """`uml_diagrams` collection: _id = '{projectId}:{featureId}', TTL with the workspace."""

    _ttl_ready = False

    def __init__(self, db: AsyncIOMotorDatabase) -> None:
        self.col = db["uml_diagrams"]

    async def save(
        self, project_id: str, feature_id: str, response: dict[str, Any], fingerprint: str, expires_at: datetime
    ) -> None:
        if not UmlRepository._ttl_ready:
            await self.col.create_index("expires_at", expireAfterSeconds=0)
            await self.col.create_index("project_id")
            UmlRepository._ttl_ready = True
        await self.col.replace_one(
            {"_id": f"{project_id}:{feature_id}"},
            {
                "_id": f"{project_id}:{feature_id}",
                "project_id": project_id,
                "feature_id": feature_id,
                "fingerprint": fingerprint,
                "response": response,
                "expires_at": expires_at,
                "updated_at": datetime.now(UTC),
            },
            upsert=True,
        )

    async def get(self, project_id: str, feature_id: str) -> dict[str, Any] | None:
        return await self.col.find_one({"_id": f"{project_id}:{feature_id}"})


class SessionRepository:
    """Updates the `sessions` documents created at upload (Week 1)."""

    def __init__(self, db: AsyncIOMotorDatabase) -> None:
        self.col = db["sessions"]

    async def set_state(self, project_id: str, state: str, feature_id: str | None = None) -> None:
        update: dict[str, Any] = {"state": state, "updated_at": datetime.now(UTC)}
        if feature_id is not None:
            update["selected_functionality"] = feature_id
        await self.col.update_many({"project_id": project_id}, {"$set": update})


class DerivedDataPurger:
    """Deletes everything derived from a project's code when the user terminates."""

    def __init__(self, db: AsyncIOMotorDatabase) -> None:
        self.db = db

    async def purge(self, project_id: str) -> None:
        await self.db["codemaps"].delete_one({"_id": project_id})
        await self.db["features"].delete_one({"_id": project_id})
        await self.db["uml_diagrams"].delete_many({"project_id": project_id})
        await self.db["test_runs"].delete_many({"project_id": project_id})