from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict, Field


class MenuItem(BaseModel):
    name: str
    category: str
    price: float
    description: str
    tags: list[str] = []
    available: bool = True
    image_url: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class MenuItemCreate(BaseModel):
    name: str
    category: str
    price: float
    description: str
    tags: list[str] = []
    available: bool = True
    image_url: str | None = None


class MenuItemOut(MenuItemCreate):
    model_config = ConfigDict(
        populate_by_name=True,
        json_schema_extra={
            "example": {
                "_id": "665a1b2c3d4e5f6a7b8c9d0e",
                "name": "Spicy Lentil Soup",
                "category": "soup",
                "price": 6.50,
                "description": "Warm red lentil soup with chili flakes",
                "tags": ["spicy", "vegan"],
                "available": True,
                "created_at": "2025-01-01T00:00:00Z",
            }
        },
    )
    id: str = Field(alias="_id")
    created_at: datetime
