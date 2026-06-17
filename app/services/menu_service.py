from app.services.api_client import get_product_by_id, get_products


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


async def get_menu_items_by_ids(item_ids: list[str]) -> list[dict]:
    all_items = await get_products(limit=200)
    id_set = set(item_ids)
    return [item for item in all_items if item.get("id") in id_set]


async def get_categories() -> list[str]:
    items = await get_products(limit=200)
    cats = {item.get("category") for item in items if item.get("category")}
    return sorted(cats)
