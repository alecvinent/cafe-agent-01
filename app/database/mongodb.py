from motor.motor_asyncio import AsyncIOMotorClient
from pymongo import ASCENDING

from app.config import settings

client: AsyncIOMotorClient | None = None


async def connect_db():
    global client
    client = AsyncIOMotorClient(
        settings.mongo_url,
        serverSelectionTimeoutMS=5000,
        connectTimeoutMS=5000,
    )
    db = client[settings.db_name]

    await db.menu_items.create_index([("name", ASCENDING)])
    await db.menu_items.create_index([("category", ASCENDING)])
    await db.menu_items.create_index([("tags", ASCENDING)])
    await db.offers.create_index([("active", ASCENDING)])
    await db.offers.create_index([("valid_until", ASCENDING)])
    await db.conversations.create_index([("session_id", ASCENDING)], unique=True)
    await db.orders.create_index([("session_id", ASCENDING)])


async def close_db():
    global client
    if client:
        client.close()
        client = None


def get_db():
    if client is None:
        raise RuntimeError("Database not connected")
    return client[settings.db_name]
