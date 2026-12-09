from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorDatabase

from app.core.config import Settings


class Mongo:
    def __init__(self) -> None:
        self._client: AsyncIOMotorClient | None = None
        self._db: AsyncIOMotorDatabase | None = None

    def connect(self, settings: Settings) -> None:
        self._client = AsyncIOMotorClient(
            settings.mongo_uri, tz_aware=True, serverSelectionTimeoutMS=5000
        )
        self._db = self._client[settings.mongo_db]

    @property
    def db(self) -> AsyncIOMotorDatabase:
        if self._db is None:
            raise RuntimeError("Mongo is not connected")
        return self._db

    def close(self) -> None:
        if self._client is not None:
            self._client.close()
        self._client = None
        self._db = None


mongo = Mongo()


async def ensure_indexes(db: AsyncIOMotorDatabase) -> None:
    await db["projects"].create_index([("status", 1), ("expires_at", 1)])
    await db["sessions"].create_index("project_id")