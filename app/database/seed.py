import asyncio

from motor.motor_asyncio import AsyncIOMotorClient

from app.config import settings


async def seed():
    client = AsyncIOMotorClient(settings.mongo_url)
    db = client[settings.db_name]

    await db.conversations.create_index("session_id", unique=True)
    await db.orders.create_index("session_id")

    print("Indexes created — menu items and offers are managed by cafe-01 API")
    client.close()


if __name__ == "__main__":
    asyncio.run(seed())
