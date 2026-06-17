from app.services.api_client import get_daily_menu_offers


async def get_active_offers() -> list[dict]:
    return await get_daily_menu_offers()


async def get_offers_for_items(item_ids: list[str], _categories: list[str]) -> list[dict]:
    offers = await get_daily_menu_offers()
    matched = []
    for offer in offers:
        pid = offer.get("productId")
        if pid and pid in item_ids:
            matched.append(offer)
    return matched


async def get_offer_by_id(offer_id: str) -> dict | None:
    offers = await get_daily_menu_offers()
    for offer in offers:
        if offer.get("productId") == offer_id:
            return offer
    return None
