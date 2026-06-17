import logging
from datetime import datetime
from typing import TypedDict

logger = logging.getLogger(__name__)

from langgraph.graph import END, StateGraph

from app.agent.intent_classifier import (
    classify_intent,
    extract_budget,
    extract_dietary_prefs,
)
from app.agent.prompt_builder import build_prompt, parse_llm_response
from app.agent.recommender import build_recommendation_context
from app.database.mongodb import get_db
from app.models.conversation import Context, Message
from app.services.api_client import get_daily_menu
from app.services.menu_service import get_all_menu_items, get_menu_item_by_id
from app.services.offer_service import get_active_offers
from app.services.order_service import create_order, get_orders_by_session


class AgentState(TypedDict):
    session_id: str
    message: str
    conversation: dict
    context: dict
    data: dict
    raw_response: str
    reply: str
    actions: list[dict]


async def load_conversation(state: AgentState) -> dict:
    db = get_db()
    conv = await db.conversations.find_one({"session_id": state["session_id"]})
    if not conv:
        conv = {
            "session_id": state["session_id"],
            "messages": [],
            "context": Context().model_dump(),
            "created_at": datetime.utcnow(),
            "updated_at": datetime.utcnow(),
        }
        await db.conversations.insert_one(conv)
    return {"conversation": conv}


async def classify_intent_node(state: AgentState) -> dict:
    conv = state["conversation"]
    context = Context(**conv.get("context", {}))
    msg = state["message"]

    context.intent = classify_intent(msg)

    prefs = extract_dietary_prefs(msg)
    if prefs:
        context.dietary_prefs = list(set(context.dietary_prefs + prefs))

    budget = extract_budget(msg)
    if budget is not None:
        context.budget_max = (
            min(filter(None, [context.budget_max, budget])) if context.budget_max else budget
        )

    return {"context": context.model_dump()}


async def _enrich_daily_menu(
    daily_items: list[dict], product_lookup: dict[str, dict]
) -> list[dict]:
    enriched = []
    for entry in daily_items:
        pid = entry.get("productId")
        product = product_lookup.get(pid) if pid else None
        enriched.append(
            {
                **entry,
                "name": product["name"] if product else pid,
                "category": product.get("category") if product else None,
                "description": product.get("description") if product else None,
            }
        )
    return enriched


async def fetch_data(state: AgentState) -> dict:
    context = Context(**state["context"])
    intent = context.intent
    data = {"items": [], "offers": [], "orders": [], "daily_menu": []}

    daily_menu_data = await get_daily_menu()
    daily_menu_date = daily_menu_data.get("date") if daily_menu_data else None
    raw_daily_items = daily_menu_data.get("items", []) if daily_menu_data else []

    if intent == "browse":
        items = await get_all_menu_items()
        offers = await get_active_offers()
        product_map = {i.get("_id"): i for i in items}
        data = {
            "items": items,
            "offers": offers,
            "daily_menu": await _enrich_daily_menu(raw_daily_items, product_map),
            "daily_menu_date": daily_menu_date,
        }

    elif intent == "recommend":
        data = await build_recommendation_context(
            dietary_prefs=context.dietary_prefs or None,
            budget_max=context.budget_max,
        )
        product_map = {i.get("_id"): i for i in data["items"]}
        data["daily_menu"] = await _enrich_daily_menu(raw_daily_items, product_map)
        data["daily_menu_date"] = daily_menu_date

    elif intent == "order":
        items = await get_all_menu_items()
        offers = await get_active_offers()
        product_map = {i.get("_id"): i for i in items}
        data = {
            "items": items,
            "offers": offers,
            "daily_menu": await _enrich_daily_menu(raw_daily_items, product_map),
            "daily_menu_date": daily_menu_date,
        }

    elif intent == "inquire":
        orders = await get_orders_by_session(state["session_id"])
        data = {"orders": orders, "daily_menu_date": daily_menu_date}

    return {"data": data}


async def generate_response(state: AgentState) -> dict:
    context = Context(**state["context"])
    data = state["data"]

    menu_date = data.get("daily_menu_date")
    if menu_date:
        logger.info("Daily menu date: %s | session: %s", menu_date, state["session_id"])

    prompt = build_prompt(context, state["message"], data)

    from app.config import settings

    if settings.llm_provider != "mock":
        raw = await _call_llm(prompt)
    else:
        raw = _mock_llm_response(state)

    reply, actions = parse_llm_response(raw)

    return {"raw_response": raw, "reply": reply, "actions": actions}


async def execute_actions(state: AgentState) -> dict:
    context = Context(**state["context"])
    session_id = state["session_id"]

    for action in state["actions"]:
        t = action.get("type")
        if t == "add_item":
            item_id = action.get("menu_item_id")
            if item_id and item_id not in context.selected_items:
                context.selected_items.append(item_id)

        elif t == "remove_item":
            item_id = action.get("menu_item_id")
            if item_id in context.selected_items:
                context.selected_items.remove(item_id)

        elif t == "apply_offer":
            context.applied_offer_id = action.get("offer_id")

        elif t == "confirm_order":
            order_items = []
            for item_id in context.selected_items:
                item = await get_menu_item_by_id(item_id)
                if item:
                    order_items.append(
                        {
                            "menu_item_id": item_id,
                            "name": item["name"],
                            "quantity": 1,
                            "unit_price": item["price"],
                        }
                    )
            if order_items:
                await create_order(
                    session_id=session_id,
                    items=order_items,
                    notes=action.get("notes"),
                    applied_offer_id=context.applied_offer_id,
                )
                context.current_order_items = order_items

        elif t == "update_prefs":
            if "dietary" in action:
                context.dietary_prefs = action["dietary"]
            if "budget" in action:
                context.budget_max = action["budget"]

    return {"context": context.model_dump()}


async def persist_conversation(state: AgentState) -> dict:
    db = get_db()
    conv = state["conversation"]

    conv["messages"].append(Message(role="user", content=state["message"]).model_dump())
    conv["messages"].append(Message(role="agent", content=state["reply"]).model_dump())
    conv["context"] = state["context"]
    conv["updated_at"] = datetime.utcnow()

    await db.conversations.replace_one({"session_id": state["session_id"]}, conv)

    return {}


def _mock_llm_response(state: AgentState) -> str:
    context = Context(**state["context"])
    data = state["data"]
    items = data.get("items", [])
    offers = data.get("offers", [])
    daily_menu = data.get("daily_menu", [])
    intent = context.intent
    lines = []

    if intent == "browse":
        if not items and not daily_menu:
            return '{"reply": "Let me check our menu... Give me just a moment!"}'
        if daily_menu:
            lines.append("Here's what's available today:")
            for entry in daily_menu:
                name = entry.get("name", entry.get("productId", "Item"))
                ptype = entry.get("type", "menu")
                price = entry.get("price", 0)
                lines.append(f"  \u2022 **{name}** (${price:.2f}) — {ptype}")
            lines.append("")
        cats = {}
        for item in items:
            cats.setdefault(item["category"], []).append(item)
        lines.append("Full menu:")
        for cat, cat_items in cats.items():
            names = ", ".join(f"{i['name']} (${i['price']:.2f})" for i in cat_items)
            lines.append(f"  **{cat.title()}**: {names}")
        if offers:
            lines.append("")
            lines.append("We also have some great deals running:")
            for o in offers:
                lines.append(f"  \u2022 {o['title']} \u2014 {o['description']}")
        lines.append("Anything catch your eye?")
        return '{"reply": "' + "\\n".join(lines).replace('"', '\\"') + '"}'

    elif intent == "recommend":
        if not items:
            return '{"reply": "Hmm, I don\\u2019t see anything matching that. Could you tell me more about what you\\u2019re craving?"}'
        lines.append("Great choices! Here's what I'd recommend:")
        for i, item in enumerate(items[:5], 1):
            lines.append(f"  {i}. **{item['name']}** \u2014 ${item['price']:.2f}")
            if item.get("description"):
                lines.append(f"     {item['description']}")
        matching_offers = [
            o
            for o in offers
            if any(
                cat in o.get("applicable_categories", [])
                for cat in set(i["category"] for i in items)
            )
        ]
        if matching_offers:
            lines.append("")
            lines.append("Don't miss these deals:")
            for o in matching_offers:
                lines.append(f"  \u2022 {o['title']} \u2014 save {o['discount_percent']:.0f}%!")
        lines.append("Want me to add any of these to your order?")
        return '{"reply": "' + "\\n".join(lines).replace('"', '\\"') + '"}'

    elif intent == "order":
        return '{"reply": "Sure! Let me check what you\\u2019d like. Which item are you interested in?"}'

    elif intent == "inquire":
        orders = data.get("orders", [])
        if orders:
            latest = orders[0]
            return (
                '{"reply": "Your latest order (#'
                + latest["_id"][-6:]
                + ") is currently **"
                + latest["status"]
                + "**. Total: $"
                + f"{latest['total']:.2f}"
                + '."}'
            )
        return '{"reply": "I don\\u2019t see any orders under this session yet. Would you like to place one?"}'

    return '{"reply": "I\\u2019m here to help with our menu and orders! What can I get for you?"}'


async def _call_llm(prompt: str) -> str:
    from app.config import settings

    if settings.llm_provider == "openrouter":
        from openai import AsyncOpenAI

        client = AsyncOpenAI(
            api_key=settings.openrouter_api_key,
            base_url="https://openrouter.ai/api/v1",
        )
        resp = await client.chat.completions.create(
            model=settings.ai_model,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.3,
        )
        return resp.choices[0].message.content or ""

    if settings.llm_provider == "openai":
        from openai import AsyncOpenAI

        client = AsyncOpenAI(api_key=settings.llm_api_key)
        resp = await client.chat.completions.create(
            model=settings.llm_model,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.3,
        )
        return resp.choices[0].message.content or ""

    if settings.llm_provider == "anthropic":
        from anthropic import AsyncAnthropic

        client = AsyncAnthropic(api_key=settings.llm_api_key)
        resp = await client.messages.create(
            model=settings.llm_model,
            max_tokens=1024,
            messages=[{"role": "user", "content": prompt}],
        )
        return resp.content[0].text if resp.content else ""

    return _mock_llm_response.__wrapped__({})


def build_graph() -> StateGraph:
    workflow = StateGraph(AgentState)

    workflow.add_node("load_conversation", load_conversation)
    workflow.add_node("classify_intent", classify_intent_node)
    workflow.add_node("fetch_data", fetch_data)
    workflow.add_node("generate_response", generate_response)
    workflow.add_node("execute_actions", execute_actions)
    workflow.add_node("persist_conversation", persist_conversation)

    workflow.set_entry_point("load_conversation")
    workflow.add_edge("load_conversation", "classify_intent")
    workflow.add_edge("classify_intent", "fetch_data")
    workflow.add_edge("fetch_data", "generate_response")
    workflow.add_edge("generate_response", "execute_actions")
    workflow.add_edge("execute_actions", "persist_conversation")
    workflow.add_edge("persist_conversation", END)

    return workflow.compile()
