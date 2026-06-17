from app.services.menu_service import get_all_menu_items
from app.services.offer_service import get_offers_for_items


async def build_recommendation_context(
    dietary_prefs: list[str] | None = None,
    budget_max: float | None = None,
    tags: list[str] | None = None,
    category: str | None = None,
) -> dict:
    items = await get_all_menu_items(max_price=budget_max, category=category)

    if dietary_prefs:
        items = [
            item for item in items if any(pref in item.get("tags", []) for pref in dietary_prefs)
        ]

    if tags:
        items = [item for item in items if any(tag in item.get("tags", []) for tag in tags)]

    item_ids = [item["_id"] for item in items]
    item_categories = list({item["category"] for item in items})

    offers = await get_offers_for_items(item_ids, item_categories)

    return {
        "items": items,
        "offers": offers,
    }
