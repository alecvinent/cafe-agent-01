import os
import re
import uuid

import httpx
import streamlit as st

st.set_page_config(
    page_title="Cafe Agent Demo",
    page_icon="☕",
    layout="wide",
)

CARD_CSS = """
<style>
.product-card {
    background: #FFF8F0;
    border: 1px solid #E8D5C4;
    border-radius: 12px;
    padding: 12px;
    margin-bottom: 12px;
    box-shadow: 0 1px 3px rgba(0,0,0,0.06);
    transition: box-shadow 0.2s;
    display: flex;
    gap: 12px;
    overflow: hidden;
}
.product-card:hover {
    box-shadow: 0 4px 12px rgba(139,69,19,0.12);
}
.product-card .card-img {
    width: 100px;
    min-width: 100px;
    height: 100px;
    object-fit: cover;
    border-radius: 8px;
    background: #F5E6D3;
}
.product-card .card-body {
    flex: 1;
    min-width: 0;
}
.product-card .card-header {
    display: flex;
    align-items: center;
    justify-content: space-between;
}
.product-card h4 {
    margin: 0 0 4px 0;
    color: #2C1810;
    font-size: 1rem;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
}
.product-card .price {
    font-size: 1.1rem;
    font-weight: 700;
    color: #8B4513;
    white-space: nowrap;
    margin-left: 8px;
}
.product-card .category {
    display: inline-block;
    font-size: 0.7rem;
    font-weight: 600;
    color: #8B4513;
    background: #F5E6D3;
    padding: 2px 8px;
    border-radius: 10px;
    margin-left: 8px;
    text-transform: uppercase;
    letter-spacing: 0.5px;
}
.product-card .tags {
    margin-top: 6px;
}
.product-card .tag {
    display: inline-block;
    font-size: 0.7rem;
    background: #E8F5E9;
    color: #2E7D32;
    padding: 2px 8px;
    border-radius: 10px;
    margin-right: 4px;
}
.product-card .desc {
    margin-top: 6px;
    font-size: 0.85rem;
    color: #5D4037;
}
</style>
"""


def _get_secret(key: str, env_var: str, default: str = "") -> str:
    return st.secrets.get(key) or os.getenv(env_var) or default


def _build_headers() -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    if st.session_state.api_key:
        headers["X-API-Key"] = st.session_state.api_key
    return headers


def _menu_card(item: dict) -> str:
    name = item.get("name", "?")
    price = item.get("price", 0)
    category = item.get("category", "")
    tags = item.get("tags", [])
    desc = item.get("description", "")
    image_url = item.get("image_url")

    tags_html = "".join(f'<span class="tag">{t}</span>' for t in tags)
    cat_html = f'<span class="category">{category}</span>' if category else ""
    img_html = f'<img class="card-img" src="{image_url}" alt="{name}" />' if image_url else ""

    return f"""
    <div class="product-card">
        {img_html}
        <div class="card-body">
            <div class="card-header">
                <h4>{name}{cat_html}</h4>
                <span class="price">${price:.2f}</span>
            </div>
            {f'<div class="desc">{desc}</div>' if desc else ""}
            {f'<div class="tags">{tags_html}</div>' if tags else ""}
        </div>
    </div>
    """


def _fetch_daily_menu(api_url: str) -> list[dict]:
    try:
        with httpx.Client(timeout=10) as client:
            resp = client.get(f"{api_url}/menu/daily", headers=_build_headers())
            resp.raise_for_status()
            return resp.json()
    except httpx.RequestError:
        return None


def _parse_product_names(text: str) -> list[str]:
    names = re.findall(r"\*\*([^*]+)\*\*", text)
    return [n.strip() for n in names if n.strip()]


def _init_session():
    if "session_id" not in st.session_state:
        st.session_state.session_id = f"demo-{uuid.uuid4().hex[:8]}"
    if "messages" not in st.session_state:
        st.session_state.messages = []
    if "context" not in st.session_state:
        st.session_state.context = {}
    if "api_url" not in st.session_state:
        st.session_state.api_url = _get_secret(
            "api_url", "CAFE_AGENT_API_URL", "http://127.0.0.1:8000"
        )
    if "api_key" not in st.session_state:
        st.session_state.api_key = _get_secret("api_key", "CAFE_AGENT_API_KEY", "")
    if "daily_menu_items" not in st.session_state:
        st.session_state.daily_menu_items = []
    if "raw_response" not in st.session_state:
        st.session_state.raw_response = {}


_init_session()

st.markdown(CARD_CSS, unsafe_allow_html=True)

with st.sidebar:
    st.header("🔌 Connection")

    api_url = st.text_input(
        "API URL",
        value=st.session_state.api_url,
        key="api_url_input",
        help="Base URL of the cafe-agent FastAPI server",
    )
    api_key = st.text_input(
        "API Key",
        value=st.session_state.api_key,
        type="password",
        key="api_key_input",
        help="Optional X-API-Key header value (leave blank if not set on server)",
    )
    st.session_state.api_url = api_url
    st.session_state.api_key = api_key

    connected = False
    try:
        with httpx.Client(timeout=5) as client:
            r = client.get(f"{api_url}/health", headers=_build_headers())
            connected = r.status_code == 200
    except httpx.RequestError:
        pass
    if connected:
        st.success("✅ Connected")
        if not st.session_state.daily_menu_items:
            st.session_state.daily_menu_items = _fetch_daily_menu(api_url) or []
    else:
        st.warning("⚠️ Not connected")

    st.divider()

    if st.button("🔄 New Conversation", use_container_width=True):
        try:
            with httpx.Client() as client:
                client.post(
                    f"{api_url}/agent/reset",
                    params={"session_id": st.session_state.session_id},
                    headers=_build_headers(),
                )
        except httpx.RequestError:
            pass
        st.session_state.session_id = f"demo-{uuid.uuid4().hex[:8]}"
        st.session_state.messages = []
        st.session_state.context = {}
        st.session_state.raw_response = {}
        st.rerun()

    st.divider()

    with st.expander("📋 Debug — Context", expanded=False):
        ctx_placeholder = st.empty()
        if st.session_state.context:
            ctx_placeholder.json(st.session_state.context)

    st.divider()
    st.header("⚡ Quick Actions")
    quick_actions = [
        "What's on the menu today?",
        "What's good?",
        "I'm feeling hungry",
        "Anything vegan?",
        "I'll take a soup",
        "Where's my order?",
    ]
    for action in quick_actions:
        if st.button(action, use_container_width=True, key=f"qa_{hash(action)}"):
            st.session_state.quick_prompt = action
            st.rerun()

    if st.session_state.daily_menu_items:
        st.divider()
        st.header("📋 Today's Menu")
        st.html("".join(_menu_card(item) for item in st.session_state.daily_menu_items))


st.title("☕ Cafe Agent Demo")
st.markdown(
    "Chat with the AI-powered cafe assistant. "
    "Browse the menu, get recommendations, apply offers, and place orders."
)

for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        if msg["role"] == "user":
            st.markdown(msg["content"])
        else:
            st.markdown(msg["content"])
            raw = msg.get("raw_response")
            if raw:
                with st.expander("📡 API Response", expanded=False):
                    st.code(str(raw), language="json")
            cards = msg.get("matched_items") or msg.get("shown_items", [])
            if cards:
                cats = {}
                for item in cards:
                    cat = item.get("category", "Other") or "Other"
                    cats.setdefault(cat, []).append(item)
                for cat, items in cats.items():
                    st.markdown(f"##### {cat.title()}")
                    st.html("".join(_menu_card(item) for item in items))

prompt = st.session_state.pop("quick_prompt", None)
if not prompt:
    prompt = st.chat_input("Ask about the menu, place an order…")

if prompt:
    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)

    with st.chat_message("assistant"):
        placeholder = st.empty()
        placeholder.markdown("⏳ Thinking…")

        try:
            with httpx.Client(timeout=30) as client:
                resp = client.post(
                    f"{api_url}/agent/chat",
                    json={
                        "session_id": st.session_state.session_id,
                        "message": prompt,
                    },
                    headers=_build_headers(),
                )
                resp.raise_for_status()
                result = resp.json()
                st.session_state.raw_response = result

            reply = result.get("reply", "")
            st.session_state.context = result.get("context", {})
            intent = st.session_state.context.get("intent", "")

            shown = []
            if st.session_state.daily_menu_items:
                if intent in ("browse", "recommend"):
                    shown = st.session_state.daily_menu_items
                else:
                    names = _parse_product_names(reply)
                    lookup = {it["name"].lower(): it for it in st.session_state.daily_menu_items}
                    shown = [lookup[n.lower()] for n in names if n.lower() in lookup]

            ctx_placeholder.json(st.session_state.context)
            placeholder.markdown(reply)

            if shown:
                cats = {}
                for item in shown:
                    cat = item.get("category", "Other") or "Other"
                    cats.setdefault(cat, []).append(item)
                for cat, items in cats.items():
                    st.markdown(f"### {cat.title()}")
                    st.html("".join(_menu_card(item) for item in items))

        except httpx.HTTPStatusError as e:
            detail = f" (HTTP {e.response.status_code})"
            reply = f"❌ **API Error:** {e.response.text}{detail}"
            placeholder.markdown(reply)
        except httpx.RequestError as e:
            reply = f"❌ **Connection Error:** Is the API running at `{api_url}`?\n\n`{e}`"
            placeholder.markdown(reply)
        except Exception as e:
            reply = f"❌ **Error:** {e}"
            placeholder.markdown(reply)

    st.session_state.messages.append(
        {
            "role": "assistant",
            "content": reply,
            "shown_items": shown,
            "raw_response": st.session_state.raw_response,
        }
    )
    st.rerun()
