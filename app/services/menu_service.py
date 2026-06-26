from urllib.parse import urljoin

from app.config import settings
from app.services.api_client import get_daily_menu, get_product_by_id, get_products


async def get_all_menu_items(
    category: str | None = None,
    tag: str | None = None,
    max_price: float | None = None,
    search: str | None = None,
) -> list[dict]:
    items = await get_products(category=category, search=search)

    if tag:
        items = [item for item in items if tag in [t.lower() for t in item.get("tags", [])]]

    if max_price is not None:
        items = [item for item in items if item.get("price", 0) <= max_price]

    return items


async def get_menu_item_by_id(item_id: str) -> dict | None:
    return await get_product_by_id(item_id)


async def get_categories() -> list[str]:
    items = await get_products(limit=200)
    cats = {item.get("category") for item in items if item.get("category")}
    return sorted(cats)


async def get_daily_menu_items() -> tuple[list[dict], str | None]:
    daily_menu_data = await get_daily_menu()
    daily_menu_date = daily_menu_data.get("date") if daily_menu_data else None
    raw_daily_items = daily_menu_data.get("items", []) if daily_menu_data else []

    all_items = await get_all_menu_items()
    product_map = {}
    for i in all_items:
        id_key = i.get("id") or i.get("_id")
        if id_key:
            product_map[id_key] = i

    enriched = []
    for entry in raw_daily_items:
        pid = entry.get("productId")
        product = product_map.get(pid) if pid else None
        raw_image = product.get("image") if product else None
        image_url = urljoin(settings.cafe_api_base_url, raw_image) if raw_image else None
        enriched.append(
            {
                **entry,
                "_id": pid,
                "name": product["name"] if product else pid,
                "category": product.get("category") if product else None,
                "description": product.get("description") if product else None,
                "tags": product.get("tags", []) if product else [],
                "image_url": image_url,
            }
        )
    return enriched, daily_menu_date
