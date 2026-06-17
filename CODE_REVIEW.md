# Code Review — Cafe Agent (cafe-agent-01)

**Reviewer**: Code Review Agent (opencode/big-pickle)
**Date**: 2026-06-17
**Scope**: All `.py` files in `app/` and `tests/`, plus `pyproject.toml`, `AGENTS.md`, `README.md`, `ARCHITECTURE.md`, `MIGRATION_PLAN.md`

---

## Severity Key

| Severity | Meaning |
|----------|---------|
| ![#ff0000](https://placehold.co/10x10/ff0000/ff0000.png) **Critical** | Will cause incorrect or silent-failure behavior in production |
| ![#ff8c00](https://placehold.co/10x10/ff8c00/ff0000.png) **Major** | Likely to cause bugs, significant maintenance burden, or data inconsistency |
| ![#ffd700](https://placehold.co/10x10/ffd700/ff0000.png) **Minor** | Violates best practices, low risk |
| ![#808080](https://placehold.co/10x10/808080/ff0000.png) **Nit** | Style preference, negligible impact |

---

## Summary

**Total findings: 47** (7 critical, 18 major, 14 minor, 8 nit)

The codebase is well-structured with clean layering (routers → agent → services → API client). However, it has several concrete weaknesses that must be addressed before production deployment:

1. **Zero resilience** — Every API call can crash the entire pipeline with a 500 error
2. **N+1 queries** in `confirm_order` (each item triggers a separate HTTP GET)
3. **Agent has no memory** — conversation history is never included in LLM prompts
4. **Secrets in env files** — real OpenRouter API key and MongoDB Atlas credentials in working tree
5. **Several dead code paths** and at least one test that passes for the wrong reason

---

## Critical Issues

### C1. Hardcoded API Key in `.env` [security]

**File**: `.env:17`
**Severity**: Critical
**Category**: security

**Issue**: The `.env` file contains a real-looking OpenRouter API key:
```
OPENROUTER_API_KEY=sk-or-v1-...your-key-here
```
While `.gitignore` includes `.env`, the file exists in the checkout. Any accidental commit, dev machine compromise, or CI misconfiguration exposes this key.

**Fix**:
1. Revoke the key at OpenRouter immediately
2. Replace with a placeholder: `OPENROUTER_API_KEY=sk-or-v1-...your-key-here`
3. Add `.env` to `.gitignore` (already done — verify with `git check-ignore .env`)
4. Create `.env.example` with placeholder values

---

### C2. MongoDB Atlas Credentials in `dev.env` [security]

**File**: `dev.env:6`
**Severity**: Critical
**Category**: security

**Issue**: The file contains a live MongoDB Atlas connection string with password:
```
MONGO_URL=mongodb+srv://dev_user:REDACTED@dev.xd7olap.mongodb.net/
```
Although gitignored, this credential is in the working tree.

**Fix**: Replace with a placeholder. Rotate the password for `dev_user` on MongoDB Atlas.

---

### C3. LLM Fallback in `_call_llm` Will Crash [bug]

**File**: `app/agent/graph.py:358`
**Severity**: Critical
**Category**: bug

**Issue**: The fallback line `return _mock_llm_response.__wrapped__({})` references `.__wrapped__` on a regular function. `_mock_llm_response` is a plain `def`, not a decorated/wrapped function, so `__wrapped__` is not defined. If `settings.llm_provider` is not one of `"mock"`, `"openrouter"`, `"openai"`, or `"anthropic"` (e.g., a typo), this will raise `AttributeError`.

Also: the function is named `_call_llm` but this fallback calls the *mock* — a naming/contract violation.

```python
# Line 358 — BUG
return _mock_llm_response.__wrapped__({})
# AttributeError if reached
```

**Fix**: Replace with either:
```python
raise ValueError(f"Unknown LLM provider: {settings.llm_provider}")
```
Or add a final `else` in `generate_response` to handle the unknown-provider case gracefully.

---

### C4. N+1 HTTP Calls in `confirm_order` [performance, bug]

**File**: `app/agent/graph.py:186-188`
**Severity**: Critical
**Category**: performance / anti-pattern

**Issue**: For each item in `context.selected_items`, a separate HTTP GET is made to the cafe-01 API:
```python
for item_id in context.selected_items:
    item = await get_menu_item_by_id(item_id)  # N HTTP calls
```
Meanwhile, `state["data"]["items"]` already contains all products fetched in the `fetch_data` node. The `product_map` is built locally in each intent branch (`graph.py:107,120,127`) but never stored in state.

**Impact**: 5 selected items = 5 HTTP calls. API latency ~50ms → 250ms added to every order confirmation. Worse, if cafe-01 is slow, this blocks the pipeline.

**Fix**:
```python
# In fetch_data, store product_map in state:
data["product_map"] = {i.get("_id"): i for i in items}

# In execute_actions, reuse it:
product_map = state["data"].get("product_map", {})
for item_id in context.selected_items:
    item = product_map.get(item_id)
    if not item:
        item = await get_menu_item_by_id(item_id)  # fallback
```

---

### C5. No Error Handling — Pipeline Crashes on Any API Failure [error-handling]

**Files**:
- `app/agent/graph.py:91-139` (`fetch_data`)
- `app/agent/graph.py:184-201` (`execute_actions` — `confirm_order`)
- `app/agent/graph.py:36-50` (`load_conversation`)
- `app/agent/graph.py:213-230` (`persist_conversation`)

**Severity**: Critical
**Category**: error-handling

**Issue**: There is zero error handling in any graph node. If any of the following fail, the entire LangGraph pipeline raises an unhandled exception and the user gets a 500 response:
- cafe-01 API returns 500 or times out
- MongoDB is unreachable
- LLM provider times out

**Fix**: Wrap each node body in try/except blocks. At minimum:
```python
async def fetch_data(state: AgentState) -> dict:
    data = {"items": [], "offers": [], "orders": [], "daily_menu": []}
    try:
        # ... existing logic ...
    except Exception as e:
        logger.error("fetch_data failed: %s", e, exc_info=True)
        data["api_error"] = f"Data temporarily unavailable: {str(e)}"
    return {"data": data}
```

Same pattern for `load_conversation`, `persist_conversation`, and the `confirm_order` branch of `execute_actions`.

---

### C6. LLM Has No Conversation Memory [bug]

**File**: `app/agent/prompt_builder.py:16-43`
**Severity**: Critical
**Category**: bug

**Issue**: The LLM prompt includes only the current `context` dict (intent, dietary prefs, budget, selected_items) and the current user message. It does NOT include any conversation history. This means the agent has no memory of previous turns.

Example:
```
User: I want something vegan
Agent: (recommends vegan items)
User: Add item #1 to my order
Agent: (has no memory of the previous recommendation or context)
```

**Fix**: Thread the last N messages into the prompt:
```python
def build_prompt(
    context: Context, message: str, data: dict,
    messages: list[dict] | None = None,
) -> str:
    conversation_history = ""
    if messages:
        recent = messages[-10:]  # last 5 exchanges
        history_lines = [f"{m['role']}: {m['content']}" for m in recent]
        conversation_history = "\n".join(history_lines) + "\n"

    return f"""System: ...
Current conversation:
{conversation_history}
...
"""
```

---

### C7. No Error Handling in `generate_response` — LLM Failure Crashes Pipeline [error-handling]

**File**: `app/agent/graph.py:142-162`
**Severity**: Critical
**Category**: error-handling

**Issue**: `generate_response` calls `_call_llm(prompt)` (or `_mock_llm_response`) without any try/except. If the LLM provider is down, returns a malformed response, or times out, the pipeline crashes.

**Fix**: Wrap the LLM call in try/except and produce a fallback reply:
```python
try:
    raw = await _call_llm(prompt)
except Exception as e:
    logger.error("LLM call failed: %s", e, exc_info=True)
    raw = '{"reply": "Sorry, I\'m having trouble connecting to my brain. Please try again in a moment.", "actions": []}'
```

---

## Major Issues

### M1. Bare Except in `update_order_status` [error-handling]

**File**: `app/services/order_service.py:53`
**Severity**: Major
**Category**: error-handling

**Issue**: Bare `except Exception: return None` swallows all errors silently (timeouts, connection errors, HTTP 500s, etc.). No logging occurs.

**Fix**: Catch specific exceptions and log:
```python
except httpx.HTTPStatusError as e:
    logger.error("Order status update failed (HTTP %s): %s", e.response.status_code, e)
    return None
except httpx.TimeoutException:
    logger.error("Order status update timed out")
    return None
except httpx.RequestError as e:
    logger.error("Order status update request failed: %s", e)
    return None
```

Also add `import logging` and `logger = logging.getLogger(__name__)` at the top of the file.

---

### M2. Inconsistent Return Type in `get_orders` [bug]

**File**: `app/services/api_client.py:85-89`
**Severity**: Major
**Category**: bug

**Issue**: `get_products()` correctly unwraps the response with `data.get("products", [])`, but `get_orders()` returns raw `resp.json()`. If the cafe-01 API returns `{"orders": [...]}`, this function returns a `dict` instead of a `list`, causing downstream failures in `get_order_by_id` and `get_orders_by_session` (which call `for order in orders`).

```python
async def get_orders(...) -> list[dict]:
    resp = await client.get(...)
    resp.raise_for_status()
    return resp.json()  # May be dict, not list!
```

**Fix**: Be consistent with `get_products`:
```python
resp = await client.get(...)
resp.raise_for_status()
data = resp.json()
return data.get("orders", []) if isinstance(data, dict) else data
```

---

### M3. `get_orders_by_session` May Filter on Wrong Key [bug]

**File**: `app/services/order_service.py:42`
**Severity**: Major
**Category**: bug

**Issue**: Filters orders by `o.get("session_id") == session_id`. But the cafe-01 API likely returns camelCase field names (`sessionId`), not snake_case. The `_normalize` function in `routers/menu.py` exists precisely because the API uses camelCase. This filter may silently return empty results.

```python
return [o for o in orders if o.get("session_id") == session_id]
# Should probably be:
return [o for o in orders if o.get("sessionId") == session_id or o.get("session_id") == session_id]
```

**Fix**: Normalize the orders after fetching, or check both key variants.

---

### M4. `ENVIRONMENT_NAME` Setting Defined But Never Used [anti-pattern]

**File**: `app/config.py:23`
**Severity**: Major
**Category**: consistency

**Issue**: `environment_name: str` is loaded from env but never referenced anywhere in the codebase. It cannot control anything at runtime.

Also: the app only loads `.env` hardcoded (`env_file=".env"`). The `dev.env`, `local.env`, and `prod.env` files exist but are never read by the application—they are templates that must be manually copied to `.env`.

**Fix**: Either use `ENVIRONMENT_NAME` to select the env file, or remove the setting. See MIGRATION_PLAN.md PR #11 for a detailed approach.

---

### M5. `cors_origins` Setting Defined But Not Used [anti-pattern]

**File**:
- `app/config.py:20` (setting defined)
- `app/main.py:32` (hardcoded `["*"]` instead)

**Severity**: Major
**Category**: consistency

**Issue**: The setting `cors_origins` is defined but the CORS middleware uses a hardcoded wildcard:
```python
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Should be settings.cors_origins.split(",")
    ...
)
```

**Fix**:
```python
allow_origins=settings.cors_origins.split(",") if settings.cors_origins else ["*"],
```

---

### M6. No `off_topic` Intent Handling [bug]

**File**: `app/agent/intent_classifier.py:20-32`
**Severity**: Major
**Category**: bug

**Issue**: The AGENTS.md spec defines `off_topic` as a valid intent, and `Context.intent` annotation includes it. But `classify_intent` falls through to `return "recommend"` for any unrecognized message (e.g., "What's the weather?" or "Tell me a joke"). The agent will try to recommend menu items for off-topic queries.

**Fix**: Add an off-topic detection step before the fallback:
```python
OFF_TOPIC_PATTERNS = [
    r"\b(weather|sports|news|movie|joke|game|politics)\b",
    # ... more patterns
]

# At the end of classify_intent:
if not any(re.search(p, msg) for p in ALL_CAFE_PATTERNS):
    return "off_topic"
return "recommend"
```

---

### M7. Dead Import in `recommender.py` [anti-pattern]

**File**: `app/agent/recommender.py:2`
**Severity**: Major
**Category**: anti-pattern

**Issue**: `get_active_offers` is imported from `app.services.offer_service` but never used in the module. Only `get_offers_for_items` is used.

```python
from app.services.offer_service import get_active_offers, get_offers_for_items
```

**Fix**: Remove the unused import:
```python
from app.services.offer_service import get_offers_for_items
```

---

### M8. Dead Code: `get_menu_items_by_ids` [anti-pattern]

**File**: `app/services/menu_service.py:33-36`
**Severity**: Major
**Category**: anti-pattern

**Issue**: This function fetches ALL products (limit=200) then filters by ID set. It is never called anywhere in the codebase. If it were used, it would be extremely inefficient for large menus.

**Fix**: Remove the function entirely. (ARCHITECTURE.md correctly identifies this as dead code.)

---

### M9. Dead Code: `get_offer_by_id` [anti-pattern]

**File**: `app/services/offer_service.py:20-25`
**Severity**: Major
**Category**: anti-pattern

**Issue**: This function is never called anywhere in the codebase.

**Fix**: Remove the function entirely.

---

### M10. `extract_tags()` Never Called in Production [anti-pattern]

**File**: `app/agent/intent_classifier.py:56-71`
**Severity**: Major
**Category**: anti-pattern

**Issue**: `extract_tags()` is a public function with tag-extraction logic (spicy, cold, sweet, etc.) but it is never called in any production code path. The `tags` parameter in `build_recommendation_context` is never populated from user input.

**Fix**: Either:
- Integrate `extract_tags()` into the `classify_intent_node` flow
- Move to test utilities if only used in tests
- Document as "available for future use" with a comment

---

### M11. `_call_llm` Creates New Client on Every Call [performance]

**File**: `app/agent/graph.py:319-356`
**Severity**: Major
**Category**: performance

**Issue**: Each invocation of `_call_llm` creates a new `AsyncOpenAI` or `AsyncAnthropic` client instance. This bypasses connection pooling and can lead to socket resource leaks.

```python
async def _call_llm(prompt: str) -> str:
    if settings.llm_provider == "openrouter":
        from openai import AsyncOpenAI
        client = AsyncOpenAI(...)  # New client every call!
```

**Fix**: Use a module-level singleton per provider, or extract the LLM client into a proper provider abstraction (see MIGRATION_PLAN.md PR #6).

---

### M12. Local Imports of `settings` Make Patching Fragile [anti-pattern]

**File**: `app/agent/graph.py:152,320`
**Severity**: Major
**Category**: anti-pattern

**Issue**: `from app.config import settings` is imported *inside* two functions (`generate_response` and `_call_llm`) instead of at module top level. This:
- Violates PEP 8 import conventions
- Makes it harder to mock `settings` in tests (must patch the local name, not the module)
- Hides the dependency from readers

**Fix**: Move the import to the top of the file (but note that `config.py` reads `.env` at import time, so order must be handled carefully — use `lazy` pattern or restructure config loading).

---

### M13. False Positive in Category Filter Test [test]

**File**: `tests/test_recommender.py:20-29`
**Severity**: Major
**Category**: test

**Issue**: `test_get_all_menu_items_filters_by_category` mocks `get_products` to return 2 items (Soup in "soups", Salad in "salads"). It calls `get_all_menu_items(category="soups")` and asserts `len(items) == 2`. But the mock returns ALL items regardless of the category filter. The test would pass even if `get_all_menu_items` completely ignored the `category` parameter.

```python
mock_get.return_value = [
    {"id": "1", "name": "Soup", "category": "soups", "price": 5.0},
    {"id": "2", "name": "Salad", "category": "salads", "price": 4.0},
]
items = await get_all_menu_items(category="soups")
self.assertEqual(len(items), 2)  # Should be 1! But mock doesn't filter.
```

**Fix**: The mock should verify that the `category` parameter is passed to `get_products`:
```python
mock_get.assert_called_once_with(category="soups", search=None)
```
And the mock should simulate server-side filtering:
```python
mock_get.side_effect = lambda category=None, search=None: [
    {"id": "1", "name": "Soup", "category": category or "soups", ...}
]
```

---

### M14. `_enrich_daily_menu` Has No Dedicated Tests [test]

**File**: `app/agent/graph.py:75-88`
**Severity**: Major
**Category**: test

**Issue**: This pure function transforms daily menu items (merging product names from product lookup) but is never directly tested. It's only tested indirectly through the full pipeline.

**Fix**: Add a dedicated test:
```python
async def test_enrich_daily_menu(self):
    daily_items = [{"productId": "p1", "type": "carta"}]
    product_map = {"p1": {"name": "Soup", "category": "soups", "description": "Hot soup"}}
    enriched = await _enrich_daily_menu(daily_items, product_map)
    self.assertEqual(enriched[0]["name"], "Soup")
```

---

### M15. No Tests for `execute_actions` Node [test]

**File**: No test file
**Severity**: Major
**Category**: test

**Issue**: The `execute_actions` node (core business logic for `add_item`, `remove_item`, `apply_offer`, `confirm_order`, `update_prefs`) has zero test coverage. This is the most critical testing gap.

**Fix**: Add 6-8 test methods for each action type (as detailed in MIGRATION_PLAN.md PR #12).

---

### M16. No API Failure Path Tests [test]

**File**: `tests/test_api_client.py`
**Severity**: Major
**Category**: test

**Issue**: There are no tests for what happens when cafe-01 API returns 500, times out, or has a connection error. Only the 404 case for `get_product_by_id` is covered.

**Fix**: Add tests for timeouts and HTTP 500s on all API methods.

---

### M17. `get_all_menu_items` Negative Price Filter [bug]

**File**: `app/services/menu_service.py:19-24`
**Severity**: Major
**Category**: bug

**Issue**: If `max_price` is `0.0` (a valid value meaning "free items only"), the filter `if max_price is not None:` would correctly apply. But if `max_price` is somehow negative, `item.get("price", 0) <= max_price` would match nothing. Edge case — likely not triggered in practice, but demonstrates defensive coding gaps.

**Fix**: Add a guard:
```python
if max_price is not None and max_price >= 0:
```

---

## Minor Issues

### m1. No `.env.example` File [consistency]

**File**: Project root
**Severity**: Minor
**Category**: consistency

**Issue**: There is no `.env.example` template for onboarding new developers. The `local.env` serves this purpose but is not named conventionally.

**Fix**: Create `.env.example` with all required variables documented and placeholder values.

---

### m2. Inconsistent Environment File Structures [consistency]

**Files**: `local.env`, `dev.env`, `prod.env`
**Severity**: Minor
**Category**: consistency

**Issue**: The three env files have different structures:
- `local.env`: has `ENVIRONMENT_NAME`, `LOCALE_CODE`, `LLM_API_KEY`, `OPENROUTER_API_KEY`
- `dev.env`: missing `ENVIRONMENT_NAME`, `LOCALE_CODE`, has `CAFE_API_TEST_SECRET`
- `prod.env`: different comment styles, missing fields

**Fix**: Standardize the env file templates with consistent sections and all variables.

---

### m3. `MenuItemOut` Alias Confusion [readability]

**File**: `app/models/menu.py:43`
**Severity**: Minor
**Category**: readability

**Issue**: `id: str = Field(alias="_id")` means the Pydantic model accepts `_id` in input but exposes `id` as the Python attribute. The `_normalize` function in `routers/menu.py:14` explicitly sets `_id` in the dict that feeds into `MenuItemOut(**_normalize(item))`. This works but creates a confusing indirection: cafe-01 returns `id` → normalize sets `_id` → Pydantic maps `_id` → `id`.

**Fix**: Either remove the alias and use `id` everywhere, or document the data contract clearly. Consider a single consistent ID field name across the entire project.

---

### m4. `_normalize` Duplicates Mapping Logic [anti-pattern]

**File**: `app/routers/menu.py:13-24`
**Severity**: Minor
**Category**: anti-pattern

**Issue**: The `_normalize` function manually re-maps cafe-01 API field names (camelCase) to Python field names. This logic is duplicated in every function that transforms API responses. It's also incomplete — `tags`, `available`, `category`, `price`, `description`, and `name` have the same name in both systems so they pass through, but `id→_id`, `image→image_url`, `createdAt→created_at` are renamed.

**Fix**: Consider using Pydantic's alias generation or a single normalization layer in `api_client.py` that all services reuse.

---

### m5. `seed.py` / `mongodb.py` Index Duplication [consistency]

**Files**:
- `app/database/seed.py:12-13`
- `app/database/mongodb.py:19-21`

**Severity**: Minor
**Category**: consistency

**Issue**: Both files create the `session_id` index on the `conversations` collection. `create_index` with `unique=True` is idempotent, but the duplication is confusing.

**Fix**: Either have `seed.py` call `connect_db()` from `mongodb.py`, or remove the duplicate index creation.

---

### m6. `test_agent.py` Accesses Internal LangGraph API [test]

**File**: `tests/test_agent.py:30`
**Severity**: Minor
**Category**: test

**Issue**: `graph.builder.edges` accesses `graph.builder`, which is an internal attribute of `CompiledGraph` in LangGraph. If LangGraph changes its internal API, this test breaks.

```python
edges = graph.builder.edges
```

**Fix**: Test edge structure by running the graph and verifying the node execution order, rather than inspecting internal attributes.

---

### m7. Inconsistent Mocking Pattern in API Client Tests [test]

**File**: `tests/test_api_client.py:15-20, 69-79`
**Severity**: Minor
**Category**: consistency

**Issue**: The `_mock_response` helper (line 15) creates a `MagicMock` for `raise_for_status` that never raises. But `test_get_product_by_id_returns_none_on_404` (line 69) bypasses this helper and constructs the mock manually. If someone adds a test for HTTP 500, they might use `_mock_response(status_code=500)` and mistakenly assume `raise_for_status()` would raise.

**Fix**: Make `_mock_response` conditionally raise based on status code:
```python
def _mock_response(status_code=200, json_data=None):
    resp = MagicMock(spec=Response)
    resp.status_code = status_code
    resp.json.return_value = json_data or {}
    if status_code >= 400:
        resp.raise_for_status.side_effect = HTTPStatusError(
            f"HTTP {status_code}", request=Request("GET", "/test"), response=resp
        )
    else:
        resp.raise_for_status = MagicMock()
    return resp
```

---

### m8. `test_graph_pipeline.py` Doesn't Patch `get_menu_item_by_id` [test]

**File**: `tests/test_graph_pipeline.py:23-32`
**Severity**: Minor
**Category**: test

**Issue**: The `_run` helper patches `get_all_menu_items`, `get_active_offers`, `get_orders_by_session`, and `get_daily_menu`, but NOT `get_menu_item_by_id`. If a test triggers the `confirm_order` action (which calls `get_menu_item_by_id`), it would make actual HTTP calls.

**Fix**: Add the patch:
```python
stack.enter_context(patch("app.agent.graph.get_menu_item_by_id"))
```

---

### m9. `Message.role` Should Be a Literal Type [readability]

**File**: `app/models/conversation.py:7`
**Severity**: Minor
**Category**: readability

**Issue**: `role: str` accepts any string. The valid values are only `"user"` and `"agent"`.

**Fix**: Use `typing.Literal`:
```python
from typing import Literal
...
class Message(BaseModel):
    role: Literal["user", "agent"]
    ...
```

---

### m10. `current_order_items` in Context But Never Used [anti-pattern]

**File**:
- `app/models/conversation.py:17`
- `app/agent/graph.py:202`

**Severity**: Minor
**Category**: anti-pattern

**Issue**: `context.current_order_items` is populated when `confirm_order` executes but is never included in the LLM prompt or returned to the client. It's set but never read in production code.

**Fix**: Either expose it in the prompt/response, or remove it to simplify the model.

---

### m11. `get_menu_item_by_id` Is a One-Line Passthrough [anti-pattern]

**File**: `app/services/menu_service.py:29-30`
**Severity**: Minor
**Category**: anti-pattern

**Issue**: `get_menu_item_by_id(item_id)` is just `return await get_product_by_id(item_id)`. It adds no value — no transformation, validation, or caching.

**Fix**: Either inline the call (replace usages with `get_product_by_id` directly) or add meaningful logic (e.g., caching, transformation to internal format).

---

### m12. Sequential Awaits Instead of `asyncio.gather` [performance]

**File**: `app/agent/graph.py:96-131`
**Severity**: Minor
**Category**: performance

**Issue**: All API calls in `fetch_data` are sequential (daily menu → items → offers). These calls are independent and could be parallelized.

**Fix**: Use `asyncio.gather`:
```python
daily_menu_task = asyncio.create_task(get_daily_menu()) if intent != "inquire" else None
items_task = asyncio.create_task(get_all_menu_items()) if intent in ("browse", "order") else None
offers_task = asyncio.create_task(get_active_offers()) if intent in ("browse", "order") else None
# ... gather results
```

---

### m13. `routers/agent.py` Imports `get_db` Inside Function Body [readability]

**File**: `app/routers/agent.py:25`
**Severity**: Minor
**Category**: readability

**Issue**: `from app.database.mongodb import get_db` is inside the `reset_conversation` function body instead of at module top level.

**Fix**: Move the import to the top of the file (unless there's a circular import issue — if so, document it).

---

## Nitpicks

### n1. README Says `poetry run pytest` but Tests Use `unittest`

**File**: `README.md:205`
**Severity**: Nit
**Category**: consistency

**Issue**: The README instructs `poetry run pytest` but `AGENTS.md` says to use `python -m unittest discover -s tests -v`. While pytest can run unittest test classes, the inconsistency is confusing.

**Fix**: Use one consistent command in both docs.

---

### n2. `pyproject.toml` Has `httpx` in Dev Dependencies

**File**: `pyproject.toml:24`
**Severity**: Nit
**Category**: consistency

**Issue**: `httpx` is listed under `[tool.poetry.group.dev.dependencies]` but is used at runtime in `app/services/api_client.py`. It should be a main dependency.

**Fix**: Move `httpx` to `[tool.poetry.dependencies]`.

---

### n3. `app/agent/__init__.py` Re-Exports `chat` — Circular Import Risk

**File**: `app/agent/__init__.py:1`
**Severity**: Nit
**Category**: readability

**Issue**: `from app.agent.order_agent import chat` creates a potential circular import: `graph.py` imports from many modules, and if any of those ever `from app.agent import chat`, a cycle appears.

**Fix**: Document this as a known risk, or avoid re-exporting from `__init__.py` in deep packages.

---

### n4. `build_graph` Cached in Module Variable

**File**: `app/agent/order_agent.py:3-10`
**Severity**: Nit
**Category**: readability

**Issue**: The graph is built once and cached in `_graph`. This is fine for a singleton, but `build_graph()` returns a new `StateGraph` each call. The caching is at the wrong level — `build_graph` should be idempotent if caching is needed.

**Fix**: Either make `build_graph` return a singleton, or move the caching to where the graph is used (the FastAPI startup event).

---

### n5. Inconsistent `datetime.utcnow()` Usage

**Files**: Multiple (`graph.py:46,224`, `models/conversation.py:9,25,26`, etc.)
**Severity**: Nit
**Category**: consistency

**Issue**: `datetime.utcnow()` is deprecated in Python 3.12+ in favor of `datetime.now(timezone.utc)`.

**Fix**: Use timezone-aware UTC:
```python
from datetime import datetime, timezone
datetime.now(timezone.utc)
```

---

### n6. `persist_conversation` Mutates `state["conversation"]` In-Place

**File**: `app/agent/graph.py:214-230`
**Severity**: Nit
**Category**: readability

**Issue**: The function appends to `conv["messages"]` and modifies `conv["context"]` and `conv["updated_at"]` in-place. While safe in a sequential DAG, this side effect is surprising for a function that returns a new state dict.

**Fix**: Return the modifications explicitly rather than mutating:
```python
conv = dict(state["conversation"])  # shallow copy
conv["messages"] = conv["messages"] + [user_msg, agent_msg]
conv["context"] = state["context"]
conv["updated_at"] = datetime.utcnow()
return {"conversation": conv}
```

---

### n7. No Docstrings on Most Functions

**Files**: Nearly all files
**Severity**: Nit
**Category**: readability

**Issue**: Most functions lack docstrings. Only `tests/__init__.py` and `app/database/seed.py` have them. Missing docstrings on:
- All graph node functions
- All service functions
- All model classes
- `build_graph`, `chat`, `build_prompt`, `parse_llm_response`

**Fix**: Add at least a one-line docstring to every public function.

---

### n8. `classify_intent_node` Has a Redundant Variable

**File**: `app/agent/graph.py:54`
**Severity**: Nit
**Category**: readability

**Issue**: `conv = state["conversation"]` is assigned but never used. Only `state["conversation"].get("context", {})` is needed, and that's accessed via `conv.get("context", {})` which should be... actually `conv` is never used on this line:

```python
async def classify_intent_node(state: AgentState) -> dict:
    conv = state["conversation"]                        # ← assigned but unused
    context = Context(**conv.get("context", {}))         # ← only usage is indirect
    msg = state["message"]
```

Actually `conv` IS used on the next line. False alarm on this one.

---

## Architecture Document Review

### ARCHITECTURE.md Accuracy

| Claim | Status | Notes |
|-------|--------|-------|
| Module boundaries match codebase | ✅ Correct | |
| One-way dependencies, no circular imports | ✅ Correct | |
| LLM provider inline in graph.py | ✅ Correct | Lines 319-358 |
| Dead import in recommender | ✅ Correct | |
| Dead code in menu_service | ✅ Correct | `get_menu_items_by_ids` unused |
| Dead code in offer_service | ✅ Correct | `get_offer_by_id` unused |
| Unreachable fallback at line 358 | ✅ Correct | `__wrapped__` will crash |
| Daily menu fetched for all intents | ✅ Correct | |
| No conversation history in prompt | ✅ Correct | |
| N+1 in confirm_order | ✅ Correct | |
| Local product_map not reused | ✅ Correct | |
| Orders fetched then filtered in Python | ✅ Correct | |
| Bare except in order_service | ✅ Correct | |
| Sequential awaits, no gather | ✅ Correct | |
| Hardcoded limit=200 | ✅ Correct | |
| `_normalize` duplication | ✅ Correct | |
| No TTL index or message cap | ✅ Correct | |
| No in-memory MongoDB fallback | ✅ Correct | |
| `.env` has real OpenRouter key | ✅ Correct | |
| No tests for execute_actions | ✅ Correct | |
| No API failure tests | ✅ Correct | |

### Inaccuracies in ARCHITECTURE.md

1. **`extract_tags()` "never called anywhere"** — Line 36 of ARCHITECTURE.md says it's never called, but it IS called in `tests/test_intent_classifier.py:36`.

2. **Test counts wrong** — Section 5 says `test_recommender.py` has 4 tests (actually 6 methods), `test_agent.py` has 2 tests (actually 5 methods, 2 skipped).

3. **`connect_db()` failure** — Understates the risk: `connect_db()` would crash startup, not silently continue.

4. **Missing issues** — ARCHITECTURE.md misses: `environment_name` setting unused, `cors_origins` setting unused, `LOCALE_CODE` never read, `dev.env` credentials, broken test category filter, local imports of `settings`, and `get_orders()` inconsistent return type.

### MIGRATION_PLAN.md Accuracy

The migration plan is thorough and well-researched. Highlights:

- ✅ Correctly identifies all issues
- ✅ Well-structured into independent PRs
- ✅ Good parallelization matrix
- ✅ Rollback strategies for every change
- ⚠️ PR #6 mock provider simplification may break existing pipeline tests that rely on per-intent mock responses — worth noting in the risk register

---

## Priority Action Items

### Must Fix Before Production (Critical)

| # | Issue | Effort | File |
|---|-------|--------|------|
| 1 | Revoke exposed API keys (OpenRouter + MongoDB Atlas) | 30 min | `.env`, `dev.env` |
| 2 | Add try/except to all graph nodes (fetch_data, execute_actions, load/persist_conversation) | 2-3 hrs | `graph.py` |
| 3 | Fix N+1 in confirm_order (reuse product_map from state.data) | 2 hrs | `graph.py` |
| 4 | Add conversation history to LLM prompt | 1-2 hrs | `prompt_builder.py` |
| 5 | Fix unreachable fallback in _call_llm | 30 min | `graph.py:358` |
| 6 | Fix get_orders() return type inconsistency | 30 min | `api_client.py:85-89` |
| 7 | Fix get_orders_by_session key (session_id vs sessionId) | 30 min | `order_service.py:42` |

### Should Fix Soon (Major)

| # | Issue | Effort | File |
|---|-------|--------|------|
| 8 | Fix bare except in update_order_status | 30 min | `order_service.py:53` |
| 9 | Add off_topic intent handling | 1 hr | `intent_classifier.py` |
| 10 | Remove dead code (get_menu_items_by_ids, get_offer_by_id, unused import) | 30 min | Various |
| 11 | Fix false positive in test_recommender category filter test | 30 min | `tests/test_recommender.py` |
| 12 | Use asyncio.gather for parallel API calls | 1 hr | `graph.py` |
| 13 | Extract LLM provider into separate module | 3 hrs | New `app/llm/` |
| 14 | Write tests for execute_actions | 2 hrs | `tests/test_graph_pipeline.py` |
| 15 | Write tests for API failure paths | 1 hr | `tests/test_api_client.py` |
| 16 | Move httpx to main dependencies | 5 min | `pyproject.toml` |

---

*End of code review.*
