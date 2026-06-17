import json
import re

from app.models.conversation import Context


def build_prompt(context: Context, message: str, data: dict) -> str:
    items_json = json.dumps(data.get("items", []), indent=2, default=str)
    offers_json = json.dumps(data.get("offers", []), indent=2, default=str)
    orders_json = json.dumps(data.get("orders", []), indent=2, default=str)
    daily_menu_json = json.dumps(data.get("daily_menu", []), indent=2, default=str)
    context_json = json.dumps(context.model_dump(), indent=2, default=str)

    return f"""System: You are a friendly cafe order assistant.
You help customers discover menu items, apply offers, and place orders.

Rules:
- Always mention prices when suggesting items.
- Always mention relevant offers and discounts.
- Never invent menu items — only recommend what exists in the database.
- Confirm the order before finalizing.
- Keep replies concise and warm.
- If the user is vague, ask 1–2 clarifying questions.

Current conversation context:
{context_json}

Available menu items (full catalog):
{items_json}

Today's daily menu (items available right now):
{daily_menu_json}

Active offers:
{offers_json}

Order history:
{orders_json}

User: {message}
Agent:"""


def parse_llm_response(raw: str) -> tuple[str, list[dict]]:
    cleaned = raw.strip()

    json_match = re.search(r"\{.*\}", cleaned, re.DOTALL)
    if json_match:
        try:
            parsed = json.loads(json_match.group())
            reply = parsed.get("reply", cleaned)
            actions = parsed.get("actions", [])
            return reply, actions
        except json.JSONDecodeError:
            pass

    return cleaned, []
