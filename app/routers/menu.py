from fastapi import APIRouter, HTTPException

from app.models.menu import MenuItemOut
from app.services.menu_service import (
    get_all_menu_items,
    get_categories,
    get_daily_menu_items,
    get_menu_item_by_id,
)

router = APIRouter()


def _normalize(item: dict) -> dict:
    return {
        "_id": item.get("id"),
        "name": item.get("name", ""),
        "category": item.get("category", ""),
        "price": item.get("price", 0),
        "description": item.get("description", ""),
        "tags": item.get("tags", []),
        "available": item.get("available", True),
        "image_url": item.get("image"),
        "created_at": item.get("createdAt") or item.get("created_at"),
    }


@router.get(
    "",
    summary="List menu items",
    description="Browse the full menu catalog. Supports filtering by category, tag, max price, or keyword search.",
    response_description="List of menu items matching the filters",
    responses={
        200: {
            "description": "Menu items",
            "content": {
                "application/json": {
                    "example": [
                        {
                            "_id": "665a1b2c3d4e5f6a7b8c9d0e",
                            "name": "Spicy Lentil Soup",
                            "category": "soup",
                            "price": 6.50,
                            "description": "Warm red lentil soup with chili flakes",
                            "tags": ["spicy", "vegan"],
                            "available": True,
                            "image_url": "/images/soup.jpg",
                            "created_at": "2025-01-01T00:00:00Z",
                        },
                        {
                            "_id": "665a1b2c3d4e5f6a7b8c9d1f",
                            "name": "Flat White",
                            "category": "beverages",
                            "price": 4.00,
                            "description": "Smooth double-shot flat white",
                            "tags": ["coffee"],
                            "available": True,
                            "image_url": "/images/flat-white.jpg",
                            "created_at": "2025-01-01T00:00:00Z",
                        },
                    ]
                }
            },
        }
    },
)
async def list_menu(
    category: str | None = None,
    tag: str | None = None,
    max_price: float | None = None,
    search: str | None = None,
) -> list[MenuItemOut]:
    items = await get_all_menu_items(category=category, tag=tag, max_price=max_price, search=search)
    return [MenuItemOut(**_normalize(item)) for item in items]


@router.get(
    "/categories",
    summary="List menu categories",
    description="Get a list of all available product categories (e.g. soups, beverages, mains, desserts).",
    response_description="Alphabetical list of category names",
    responses={
        200: {
            "description": "Categories",
            "content": {
                "application/json": {"example": ["beverages", "desserts", "mains", "soups"]}
            },
        }
    },
)
async def list_categories() -> list[str]:
    return await get_categories()


@router.get(
    "/daily",
    summary="List today's daily menu",
    description="Get the list of items available on today's daily menu, enriched with product details (name, price, category, tags).",
    response_description="Today's daily menu items",
    responses={
        200: {
            "description": "Daily menu items",
            "content": {
                "application/json": {
                    "example": [
                        {
                            "productId": "665a1b2c3d4e5f6a7b8c9d0e",
                            "type": "menu",
                            "price": 6.50,
                            "_id": "665a1b2c3d4e5f6a7b8c9d0e",
                            "name": "Spicy Lentil Soup",
                            "category": "soup",
                            "description": "Warm red lentil soup with chili flakes",
                            "tags": ["spicy", "vegan"],
                        }
                    ]
                }
            },
        }
    },
)
async def list_daily_menu() -> list[dict]:
    items, _ = await get_daily_menu_items()
    return items


@router.get(
    "/{item_id}",
    summary="Get a menu item by ID",
    description="Retrieve a single menu item by its unique identifier.",
    response_description="The requested menu item",
    responses={
        200: {
            "description": "Menu item found",
            "content": {
                "application/json": {
                    "example": {
                        "_id": "665a1b2c3d4e5f6a7b8c9d0e",
                        "name": "Spicy Lentil Soup",
                        "category": "soup",
                        "price": 6.50,
                        "description": "Warm red lentil soup with chili flakes",
                        "tags": ["spicy", "vegan"],
                        "available": True,
                        "image_url": "/images/soup.jpg",
                        "created_at": "2025-01-01T00:00:00Z",
                    }
                }
            },
        },
        404: {
            "description": "Menu item not found",
            "content": {"application/json": {"example": {"detail": "Menu item not found"}}},
        },
    },
)
async def get_menu_item(item_id: str) -> MenuItemOut:
    item = await get_menu_item_by_id(item_id)
    if not item:
        raise HTTPException(status_code=404, detail="Menu item not found")
    return MenuItemOut(**_normalize(item))
