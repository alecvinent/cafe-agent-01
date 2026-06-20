import hashlib
import logging
import re
from datetime import UTC, datetime
from typing import TypedDict

logger = logging.getLogger(__name__)

from langgraph.graph import END, StateGraph

from app.agent.intent_classifier import (
    classify_intent,
    extract_budget,
    extract_dietary_prefs,
    extract_tags,
)
from app.agent.prompt_builder import build_prompt, parse_llm_response
from app.database.mongodb import get_db
from app.models.conversation import Context, Message
from app.services.menu_service import get_daily_menu_items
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
            "created_at": datetime.now(UTC),
            "updated_at": datetime.now(UTC),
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

    tags = extract_tags(msg)
    if tags:
        context.tag_prefs = list(set(context.tag_prefs + tags))

    budget = extract_budget(msg)
    if budget is not None:
        context.budget_max = (
            min(filter(None, [context.budget_max, budget])) if context.budget_max else budget
        )

    return {"context": context.model_dump()}


async def fetch_data(state: AgentState) -> dict:
    context = Context(**state["context"])
    intent = context.intent
    data = {"items": [], "offers": [], "orders": [], "daily_menu": []}

    enriched_daily, daily_menu_date = await get_daily_menu_items()

    if intent == "browse":
        offers = await get_active_offers()
        data = {
            "items": enriched_daily,
            "offers": offers,
            "daily_menu": enriched_daily,
            "daily_menu_date": daily_menu_date,
        }

    elif intent == "recommend":
        offers = await get_active_offers()
        filtered = enriched_daily
        if context.dietary_prefs:
            filtered = [
                item
                for item in filtered
                if any(pref in item.get("tags", []) for pref in context.dietary_prefs)
            ]
        if context.tag_prefs:
            filtered = [
                item
                for item in filtered
                if any(pref in item.get("tags", []) for pref in context.tag_prefs)
            ]
        if context.budget_max is not None:
            filtered = [item for item in filtered if item.get("price", 0) <= context.budget_max]
        data = {
            "items": filtered,
            "offers": offers,
            "daily_menu": enriched_daily,
            "daily_menu_date": daily_menu_date,
        }

    elif intent == "order":
        offers = await get_active_offers()
        data = {
            "items": enriched_daily,
            "offers": offers,
            "daily_menu": enriched_daily,
            "daily_menu_date": daily_menu_date,
        }

    elif intent == "inquire":
        orders = await get_orders_by_session(state["session_id"])
        data = {"orders": orders, "daily_menu_date": daily_menu_date}

    elif intent == "off_topic":
        offers = await get_active_offers()
        data = {
            "items": enriched_daily,
            "offers": offers,
            "daily_menu": enriched_daily,
            "daily_menu_date": daily_menu_date,
        }

    return {"data": data}


async def generate_response(state: AgentState) -> dict:
    context = Context(**state["context"])
    data = state["data"]

    menu_date = data.get("daily_menu_date")
    if menu_date:
        hashed = hashlib.sha256(state["session_id"].encode()).hexdigest()[:12]
        logger.info("Daily menu date: %s | session: %s", menu_date, hashed)

    from app.config import settings

    prompt = build_prompt(
        context,
        state["message"],
        data,
        whatsapp_contact=settings.whatsapp_contact,
    )

    if settings.llm_provider != "mock":
        raw = await _call_llm(prompt)
    else:
        try:
            raw = _mock_llm_response(state)
        except (KeyError, TypeError, ValueError) as e:
            logger.error("Mock LLM response failed: %s", e)
            raw = '{"reply": "Let me check our menu... Give me just a moment!", "actions": []}'

    reply, actions = parse_llm_response(raw)

    return {"raw_response": raw, "reply": reply, "actions": actions}


VALID_ACTIONS = {"add_item", "remove_item", "apply_offer", "confirm_order", "update_prefs"}
ALLOWED_ITEM_ID_PATTERN = re.compile(r"^[a-zA-Z0-9_-]+$")


async def execute_actions(state: AgentState) -> dict:
    context = Context(**state["context"])
    session_id = state["session_id"]
    hashed_session = hashlib.sha256(session_id.encode()).hexdigest()[:12]

    product_lookup = {i.get("_id"): i for i in state["data"].get("items", [])}

    for action in state["actions"]:
        t = action.get("type")
        if t not in VALID_ACTIONS:
            logger.warning("Unknown action type: %s | session: %s", t, hashed_session)
            continue

        if t in ("add_item", "remove_item"):
            item_id = action.get("menu_item_id", "")
            if not ALLOWED_ITEM_ID_PATTERN.match(str(item_id)):
                logger.warning("Invalid menu_item_id: %s | session: %s", item_id, hashed_session)
                continue
            if t == "add_item":
                if item_id not in context.selected_items:
                    context.selected_items.append(item_id)
            else:
                if item_id in context.selected_items:
                    context.selected_items.remove(item_id)

        elif t == "apply_offer":
            offer_id = action.get("offer_id")
            if offer_id and ALLOWED_ITEM_ID_PATTERN.match(str(offer_id)):
                context.applied_offer_id = offer_id
            elif offer_id:
                logger.warning("Invalid offer_id: %s | session: %s", offer_id, hashed_session)

        elif t == "confirm_order":
            order_items = []
            for item_id in context.selected_items:
                item = product_lookup.get(item_id)
                if item:
                    order_items.append(
                        {
                            "menu_item_id": item_id,
                            "name": item.get("name", ""),
                            "quantity": 1,
                            "unit_price": item.get("price", 0),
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
                logger.info(
                    "Order confirmed | session=%s | items=%s | offer=%s",
                    hashed_session,
                    [i["menu_item_id"] for i in order_items],
                    context.applied_offer_id,
                )

        elif t == "update_prefs":
            if "dietary" in action:
                context.dietary_prefs = action["dietary"]
            if "budget" in action:
                context.budget_max = action["budget"]

    return {"context": context.model_dump()}


MAX_MESSAGES = 50


async def persist_conversation(state: AgentState) -> dict:
    db = get_db()
    conv = state["conversation"]

    conv["messages"].append(Message(role="user", content=state["message"]).model_dump())
    conv["messages"].append(Message(role="agent", content=state["reply"]).model_dump())
    conv["messages"] = conv["messages"][-MAX_MESSAGES:]
    conv["context"] = state["context"]
    conv["updated_at"] = datetime.now(UTC)

    await db.conversations.replace_one({"session_id": state["session_id"]}, conv)

    logger.info(
        "Conversation persisted | session=%s | msg_count=%d",
        hashlib.sha256(state["session_id"].encode()).hexdigest()[:12],
        len(conv["messages"]),
    )

    return {}


def _mock_llm_response(state: AgentState) -> str:
    context = Context(**state["context"])
    data = state["data"]
    items = data.get("items", [])
    offers = data.get("offers", [])
    daily_menu = data.get("daily_menu", [])
    intent = context.intent
    lines = []

    from app.config import settings

    whatsapp = settings.whatsapp_contact

    def _no_menu_reply():
        if whatsapp:
            return (
                '{"reply": "It seems we don\\u2019t have daily menu items available right now. '
                + "For orders or inquiries, please contact us directly on WhatsApp at **"
                + whatsapp
                + '".}'
            )
        return '{"reply": "Let me check our menu... Give me just a moment!"}'

    if intent == "browse":
        if not daily_menu:
            return _no_menu_reply()

        msg = state.get("message", "").lower().strip()
        is_greeting = bool(
            re.search(r"\b(hi|hello|hey|good morning|good afternoon|good evening)\b", msg)
        )

        if is_greeting:
            lines.append("Hello there! Welcome to **Yordan Bistró**! ☕")
            lines.append("")
        lines.append("Here's what's available on our menu today:")
        for entry in daily_menu:
            name = entry.get("name", entry.get("productId", "Item"))
            price = entry.get("price", 0)
            tags = entry.get("tags", [])
            desc = entry.get("description", "")
            details = desc
            if tags:
                details = details + f" [{', '.join(tags)}]" if details else f"[{', '.join(tags)}]"
            detail_str = f" — {details}" if details else ""
            lines.append(f"  \u2022 **{name}** \u2014 ${price:.2f}{detail_str}")
        if offers:
            lines.append("")
            lines.append("We also have some great deals running:")
            for o in offers:
                title = o.get("title", "")
                disc = o.get("discount_percent", 0)
                desc = o.get("description", "")
                lines.append(f"  \u2022 **{title}** ({disc:.0f}% off) \u2014 {desc}")
        lines.append("")
        lines.append("Most items can be customized \u2014 ask me about add-ons or variations!")
        lines.append("What sounds good to you today?")
        return '{"reply": "' + "\\n".join(lines).replace('"', '\\"') + '"}'

    elif intent == "recommend":
        if not items:
            return _no_menu_reply()
        lines.append("Great choices! Here's what I'd recommend:")
        for i, item in enumerate(items[:5], 1):
            name = item.get("name", item.get("productId", "Item"))
            price = item.get("price", 0)
            tags = item.get("tags", [])
            desc = item.get("description", "")
            details = desc
            if tags:
                details = details + f" [{', '.join(tags)}]" if details else f"[{', '.join(tags)}]"
            detail_str = f" — {details}" if details else ""
            lines.append(f"  {i}. **{name}** \u2014 ${price:.2f}{detail_str}")
        matching_offers = [
            o
            for o in offers
            if any(
                cat in o.get("applicable_categories", [])
                for cat in set(i.get("category", "") for i in items)
            )
        ]
        if matching_offers:
            lines.append("")
            lines.append("Don't miss these deals:")
            for o in matching_offers:
                title = o.get("title", "Deal")
                disc = o.get("discount_percent", 0)
                lines.append(f"  \u2022 {title} \u2014 save {disc:.0f}%!")
        lines.append("")
        lines.append("Want me to add any of these to your order?")
        return '{"reply": "' + "\\n".join(lines).replace('"', '\\"') + '"}'

    elif intent == "order":
        if not daily_menu:
            return _no_menu_reply()
        lines.append("Sure! Here's what we have today \u2014 take your pick:")
        for entry in daily_menu:
            name = entry.get("name", entry.get("productId", "Item"))
            price = entry.get("price", 0)
            tags = entry.get("tags", [])
            desc = entry.get("description", "")
            details = desc
            if tags:
                details = details + f" [{', '.join(tags)}]" if details else f"[{', '.join(tags)}]"
            detail_str = f" — {details}" if details else ""
            lines.append(f"  \u2022 **{name}** \u2014 ${price:.2f}{detail_str}")
        lines.append("")
        lines.append("Which item would you like to order?")
        return '{"reply": "' + "\\n".join(lines).replace('"', '\\"') + '"}'

    elif intent == "inquire":
        orders = data.get("orders", [])
        if orders:
            latest = orders[0]
            order_id = str(latest.get("_id", ""))[-6:]
            status = latest.get("status", "unknown")
            total = latest.get("total", 0)
            return (
                '{"reply": "Your latest order (#'
                + order_id
                + ") is currently **"
                + status
                + "**. Total: $"
                + f"{total:.2f}"
                + '."}'
            )
        return '{"reply": "I don\\u2019t see any orders under this session yet. Would you like to place one?"}'

    elif intent == "off_topic":
        return (
            '{"reply": "I\\u2019m here to help with our cafe menu and orders! '
            + "Feel free to ask about today\\u2019s specials, place an order, "
            + 'or check on an existing one. What can I do for you?"}'
        )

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

    raise ValueError(f"Unknown LLM provider: {settings.llm_provider}")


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
