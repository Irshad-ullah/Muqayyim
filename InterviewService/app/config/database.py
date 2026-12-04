"""MongoDB connection of InterviewService (interview_db), mirroring AIServices/backend/app/config/database.py."""

import logging

from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorDatabase

from app.config.settings import settings

logger = logging.getLogger(__name__)

db_client = None
database = None


async def connect_to_mongo() -> None:
    """Connect and create the indexes (the first real round-trip: fails here if MongoDB is down)."""
    global db_client, database
    # tz_aware: datetimes come back as aware UTC, so every API datetime carries its offset (+00:00). A naive value
    # was sent without one and browsers read it as local time (Module 8: questions looked 5 hours old in Karachi).
    db_client = AsyncIOMotorClient(settings.MONGODB_URL, tz_aware=True)
    database = db_client[settings.INTERVIEW_DB_NAME]
    try:
        await create_indexes(database)
        logger.info("Connected to MongoDB (%s)", settings.INTERVIEW_DB_NAME)
    except Exception as exc:  # noqa: BLE001 — the API still starts; /health reports the database state
        logger.error("MongoDB connection/index setup failed: %s", type(exc).__name__)


async def close_mongo_connection() -> None:
    global db_client
    if db_client:
        db_client.close()


async def create_indexes(db) -> None:
    from app.services.llm.client import ensure_llm_indexes

    await ensure_llm_indexes(db)  # llm_limits / llm_cache / llm_usage
    from app.services.interview.sessions import ensure_indexes as ensure_session_indexes

    await ensure_session_indexes(db)  # interview_sessions


def get_database() -> AsyncIOMotorDatabase | None:
    return database
