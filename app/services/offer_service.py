from app.services.api_client import get_daily_menu_offers


async def get_active_offers() -> list[dict]:
    return await get_daily_menu_offers()


async def get_offers_for_items(item_ids: list[str]) -> list[dict]:
    offers = await get_daily_menu_offers()
    matched = []
    for offer in offers:
        pid = offer.get("productId")
        if pid and pid in item_ids:
            matched.append(offer)
    return matched
