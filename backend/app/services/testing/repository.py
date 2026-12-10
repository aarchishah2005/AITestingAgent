from datetime import datetime

from motor.motor_asyncio import AsyncIOMotorDatabase

from app.models.run import RunRecord


class RunRepository:
    """`test_runs` collection: _id = runId, TTL with the workspace."""

    _ready = False

    def __init__(self, db: AsyncIOMotorDatabase) -> None:
        self.col = db["test_runs"]

    async def save(self, run: RunRecord, expires_at: datetime) -> None:
        if not RunRepository._ready:
            await self.col.create_index("expires_at", expireAfterSeconds=0)
            await self.col.create_index([("project_id", 1), ("created_at", -1)])
            RunRepository._ready = True
        await self.col.replace_one(
            {"_id": run.run_id},
            {
                "_id": run.run_id, "project_id": run.project_id, "created_at": run.created_at,
                "run": run.model_dump(mode="json"), "expires_at": expires_at,
            },
            upsert=True,
        )

    async def get(self, project_id: str, run_id: str) -> RunRecord | None:
        doc = await self.col.find_one({"_id": run_id, "project_id": project_id})
        return RunRecord.model_validate(doc["run"]) if doc else None

    async def latest(self, project_id: str) -> RunRecord | None:
        doc = await self.col.find_one({"project_id": project_id}, sort=[("created_at", -1)])
        return RunRecord.model_validate(doc["run"]) if doc else None