# Cafe Agent — Architecture Blueprint

## Summary

The project is a **FastAPI + LangGraph agent** that proxies natural-language cafe ordering between a client and the **cafe-01 HTTP API**, using **MongoDB only for conversation persistence**. A user message flows through six LangGraph nodes: load conversation, classify intent (regex), fetch data (HTTP to cafe-01), generate response (LLM or mock), execute actions (mutate context / POST orders), persist to MongoDB. The architecture follows a clean layering (routers → agent → services → HTTP client) with Pydantic models at the boundaries. It is well-structured for its current scope but has several concrete weaknesses — eager sequential API calls with no resilience, N+1 fetches in the action executor, no caching, a leaky LLM abstraction embedded in the graph, and test gaps around error paths and the execute_actions node.

---

## 1. Module Boundaries

```
app/
├── routers/          # HTTP layer — fastapi APIRouters (agent, menu, orders)
├── agent/            # Business logic — LangGraph pipeline (graph.py, intent_classifier.py,
│                     #   prompt_builder.py, recommender.py, order_agent.py)
├── services/         # Cafe-01 API client layer (api_client.py + wrappers)
├── models/           # Pydantic schemas
├── database/         # MongoDB via motor (mongodb.py, seed.py)
├── config.py         # pydantic-settings
├── main.py           # FastAPI app, lifespan, CORS
└── __main__.py       # uvicorn runner
```

### What works well

- **Dependency direction is one-way**: routers → agent → services → api_client. No circular imports.
- **Separation of concerns**: routers handle HTTP, agent handles flow logic, services handle external API calls.
- **Thin routers**: `/routers/agent.py` (29 lines), `/routers/menu.py` (50 lines), `/routers/orders.py` (43 lines) — they only validate input and call into the agent or services.

### What needs attention

| Issue | Location | Description |
|-------|----------|-------------|
| **LLM provider inline in graph** | `app/agent/graph.py:152-358` | `_call_llm()` and `_mock_llm_response()` live inside `graph.py`, not a separate provider module. The mock is tightly coupled to graph state and hard to reuse. |
| **Dead private import** | `app/agent/recommender.py:2` | `from app.services.offer_service import get_active_offers` — imported but never used. |
| **Unused module-level functions** | `app/agent/intent_classifier.py:56` | `extract_tags()` is defined but never called anywhere in the project. |
| **Unused service functions** | `app/services/menu_service.py:33-36` | `get_menu_items_by_ids()` is defined but never called. |
| | `app/services/offer_service.py:20-25` | `get_offer_by_id()` is defined but never called. |
| **Fragile fallback** | `app/agent/graph.py:358` | `return _mock_llm_response.__wrapped__({})` is unreachable (the three `if` branches cover all providers) and would crash if reached — no `__wrapped__` attribute exists on the function. |

### Circular import risk

None today, but note a latent risk: `app/agent/__init__.py` re-exports `chat` from `order_agent`, which imports from `graph`, which imports from many modules. If any of those modules ever `from app.agent import chat`, a cycle appears. The current code avoids this.

---

## 2. Data Flow — Full Trace

### Message: "What's good today?"

```
Client → POST /agent/chat {session_id, message}
  │
  ├─ routers/agent.py:agent_chat()
  │   └─ agent/order_agent.py:chat()
  │       └─ agent/graph.py:build_graph().ainvoke(state)
  │
  ├─ [Node] load_conversation
  │   └─ mongodb.py:get_db().conversations.find_one(session_id)
  │       → If none: insert_one() with fresh Context
  │       → state["conversation"] = raw MongoDB doc (dict)
  │
  ├─ [Node] classify_intent_node
  │   ├─ classify_intent("What's good today?") → "recommend"
  │   ├─ extract_dietary_prefs() → []
  │   ├─ extract_budget() → None
  │   └─ state["context"] = Context(...).model_dump()
  │
  ├─ [Node] fetch_data
  │   ├─ get_daily_menu() ← HTTP GET /daily-menu  ← ALWAYS fetched (even for "inquire")
  │   ├─ build_recommendation_context()
  │   │   ├─ get_all_menu_items() ← HTTP GET /products
  │   │   └─ get_offers_for_items() ← HTTP GET /daily-menu (again)
  │   ├─ _enrich_daily_menu()  ← merges product names into daily items
  │   └─ state["data"] = {items, offers, daily_menu, daily_menu_date}
  │
  ├─ [Node] generate_response
  │   ├─ build_prompt(context, message, data) → large text prompt
  │   ├─ _call_llm(prompt) or _mock_llm_response(state)
  │   └─ parse_llm_response(raw) → (reply, actions)
  │
  ├─ [Node] execute_actions
  │   └─ walks actions list, mutates context
  │       ├─ add_item → context.selected_items.append()
  │       ├─ confirm_order → for each item:
  │       │     get_menu_item_by_id() ← HTTP GET /products/{id}  ← N+1!
  │       │   then create_order() ← HTTP POST /orders
  │       └─ update_prefs → context.dietary_prefs / budget_max
  │
  └─ [Node] persist_conversation
      └─ append user & agent messages, replace_one() to MongoDB
```

### Problems in the data flow

| Problem | Impact | Location |
|---------|--------|----------|
| **Daily menu fetched for ALL intents** | Unnecessary HTTP call for `inquire` intent | `graph.py:96-102` — daily menu fetch is outside the intent branches |
| **Conversation history not in prompt** | LLM has no memory of previous turns; only `context` dict is included | `prompt_builder.py:27-28` — only `context_json` is passed, not `messages` |
| **N+1 in confirm_order** | Each selected item triggers an HTTP GET | `graph.py:186-188` — `for item_id in items: await get_menu_item_by_id(item_id)` |
| **Data already in state.data but not reused** | `items` were already fetched in `fetch_data`, but `execute_actions` re-fetches them | Same — the product lookup map exists in `data.items` but is not passed forward |
| **Orders fetched but may be stale** | `get_orders_by_session` fetches all orders and filters in Python (no server-side query) | `order_service.py:40-42` — `api_list(limit=200)` then Python filter |

---

## 3. Error Handling

### Current state

| Scenario | Current behavior | Rating |
|----------|-----------------|--------|
| **cafe-01 API down in `fetch_data`** | `raise_for_status()` → HTTP error → pipeline fails, 500 to client | ❌ |
| **cafe-01 API down in `confirm_order`** | Same — `create_order()` calls `raise_for_status()` | ❌ |
| **MongoDB down at startup** | `connect_db()` is awaited but ignored if it fails → `get_db()` later raises `RuntimeError` | ❌ |
| **MongoDB down mid-session** | `load_conversation` / `persist_conversation` crash the pipeline | ❌ |
| **LLM provider timeout** | HTTP timeout → `_call_llm` raises → pipeline fails | ❌ |
| **Menu item not found (404)** | `get_product_by_id` returns `None` gracefully | ✅ |
| **Daily menu not found (404)** | `get_daily_menu` returns `None` gracefully | ✅ |
| **Order status update fails** | Bare `except Exception: return None` swallows all errors | ⚠️ `order_service.py:53` |

### Recommendations

1. **Wrap `fetch_data` in a try/except** — return partial data with a fallback flag rather than crashing the pipeline:
   ```python
   async def fetch_data(state):
       data = {"items": [], "offers": [], ...}
       try:
           daily_menu_data = await get_daily_menu()
       except Exception:
           daily_menu_data = None
           data["api_error"] = "Menu data temporarily unavailable"
       # ... proceed with partial data
   ```

2. **Make the graph node error-tolerant** — Each node should catch and continue, or route to an error-handling node. LangGraph supports conditional edges.

3. **Add retry with backoff** for cafe-01 API calls (use `tenacity` or a simple wrapper around `api_client`).

4. **In-memory fallback for MongoDB** — If MongoDB is unreachable, keep conversation in a `dict` in memory. This makes dev/testing easier and prevents total failure.

5. **Remove the bare `except`** in `order_service.py:53` — catch specific exceptions (e.g., `HTTPStatusError`, `TimeoutException`).

---

## 4. Caching

### Current state

`_get_client()` creates a singleton `AsyncClient` with connection pooling, but every request does fresh HTTP GETs to cafe-01. No cache layer exists.

### Cache candidates

| Data | Staleness tolerance | Recommended TTL | Location to add |
|------|--------------------|-----------------|-----------------|
| Products (`GET /products`) | Minutes (menu changes rarely) | 60–300s | `menu_service.py:get_all_menu_items()` |
| Daily menu (`GET /daily-menu`) | Minutes (changes daily, but could be updated) | 60–300s | `api_client.py:get_daily_menu()` |
| Offers (derived from daily menu) | Same as daily menu | 60–300s | `offer_service.py:get_daily_menu_offers()` |

### Implementation options

**Option A: Simple in-memory cache with TTL** (recommended for now)

```python
# app/services/cache.py
import time
from collections import OrderedDict

_cache: OrderedDict = OrderedDict()

async def cached(fn, key: str, ttl: int):
    now = time.monotonic()
    if key in _cache and _cache[key]["expires"] > now:
        return _cache[key]["value"]
    value = await fn()
    _cache[key] = {"value": value, "expires": now + ttl}
    return value
```

Apply in `menu_service.get_all_menu_items()` and `api_client.get_daily_menu()`.

**Option B: Use `aiocache` or `cachetools`** with TTLCache for thread-safety and TTL expiry.

**Option C: Response cache headers** — If cafe-01 returns `Cache-Control` or `ETag`, the `AsyncClient` could leverage conditional requests (less control, but simpler).

### Trade-off

Caching adds stale-data risk. For a cafe menu that changes infrequently, 60s TTL is safe. The current architecture already treats cafe-01 as "source of truth" — cache just reduces latency and improves resilience when cafe-01 is momentarily down.

---

## 5. Test Coverage Gaps

### Current coverage

| File | Lines | Tests | Coverage (approx) |
|------|-------|-------|-------------------|
| `intent_classifier.py` | 71 | 7 | ~90% — good |
| `prompt_builder.py` | 59 | 6 | ~90% — good |
| `api_client.py` | 104 | 7 | ~60% — missing error paths |
| `menu_service.py` | 42 | 3 | ~50% — no error tests |
| `offer_service.py` | 25 | 0 | 0% — no dedicated tests |
| `order_service.py` | 54 | 0 | 0% — no dedicated tests |
| `graph.py` | 379 | 6 (in pipeline) | ~40% — many branches untested |
| `recommender.py` | 37 | 4 | ~80% |
| `order_agent.py` | 34 | 2 (in test_agent) | ~50% |

### Critical gaps

| Gap | Risk | Suggested test file |
|-----|------|-------------------|
| **`execute_actions` node untested** | `confirm_order`, `add_item`, `remove_item`, `apply_offer`, `update_prefs` all have zero test coverage | `test_graph_pipeline.py` — add: `test_execute_add_item`, `test_execute_confirm_order`, `test_execute_remove_nonexistent` |
| **API failure paths** | If cafe-01 returns 500 or timeout, the pipeline has no resilience | `test_api_client.py` — add: `test_get_products_timeout`, `test_get_products_500` |
| **`fetch_data` by intent** | Browse, recommend, order, inquire branches have different data shapes | `test_graph_pipeline.py` — add: `test_fetch_data_browse`, `test_fetch_data_inquire` |
| **MongoDB failure** | No tests for offline DB behavior | `test_graph_pipeline.py` — add: `test_load_conversation_db_down` (mock `get_db` to raise) |
| **Off-topic messages** | Default fallback to "recommend" may be wrong for off-topic | `test_intent_classifier.py` — add: `test_classify_off_topic` |
| **Concurrent sessions** | No testing of parallel requests sharing state | `test_agent.py` — add: `test_concurrent_sessions` |
| **`execute_actions` N+1** | No test verifying items are looked up once, not N times | `test_graph_pipeline.py` — assert `get_menu_item_by_id` call count |
| **Edge cases in `parse_llm_response`** | Nested JSON, unicode escapes, malicious input | `test_prompt_builder.py` — add: `test_parse_malicious_json`, `test_parse_unicode` |
| **`_enrich_daily_menu`** | No tests for enrichment logic | `test_graph_pipeline.py` — add: `test_enrich_daily_menu` |
| **`update_order_status`** | Bare except swallows errors | `test_order_service.py` — add (there is no file yet) |

### Priority for filling gaps

1. `execute_actions` — core business logic, completely untested
2. API failure paths — resilience is critical for production
3. `fetch_data` by intent — data shape varies, each branch should be tested
4. Off-topic handling — affects user experience
5. MongoDB failure — important for resilience

---

## 6. LLM Provider Abstraction

### Current design

`_call_llm()` in `graph.py:319-358` is a monolithic function with `if/elif/elif` for each provider. `_mock_llm_response()` in `graph.py:233-316` is a large function tightly coupled to graph state.

### Problems

1. **No provider interface** — Adding a new provider (e.g., Google Gemini) requires editing `graph.py`.
2. **Mock is too complex** — It reimplements prompt→response logic and depends on `AgentState`. It's hard to maintain and test.
3. **Dead fallback** — Line 358 is unreachable and would crash.
4. **Testing** — Tests can't easily swap providers; they must patch `generate_response` or run the mock.

### Recommended architecture

```
app/llm/
├── __init__.py          # exports get_llm()
├── base.py              # abstract LLMProvider class
├── openai_provider.py   # OpenAI / OpenRouter
├── anthropic_provider.py
├── mock_provider.py     # simple canned responses for dev
└── factory.py           # creates provider from settings
```

```python
# app/llm/base.py
from abc import ABC, abstractmethod

class LLMProvider(ABC):
    @abstractmethod
    async def generate(self, prompt: str, context: dict | None = None) -> str: ...
```

```python
# app/llm/mock_provider.py
class MockProvider(LLMProvider):
    async def generate(self, prompt: str, **kwargs) -> str:
        # Return a predefined response based on intent keywords in prompt
        return '{"reply": "Sure! What can I get for you?", "actions": []}'
```

This lets tests inject a `MockProvider` with predictable responses without patching the entire graph. The `generate_response` node becomes:

```python
async def generate_response(state):
    provider = get_llm()
    prompt = build_prompt(...)
    raw = await provider.generate(prompt, context=state["context"])
    reply, actions = parse_llm_response(raw)
    return {"raw_response": raw, "reply": reply, "actions": actions}
```

---

## 7. Session Management

### Current design

- MongoDB collection `conversations` stores `{session_id, messages[], context{}, created_at, updated_at}`
- `load_conversation`: `find_one()` or `insert_one()`
- `persist_conversation`: `replace_one()`
- No TTL index → conversations grow unbounded
- No in-memory fallback

### Risks

| Risk | Scenario |
|------|----------|
| **MongoDB unreachable** | Pipeline crashes at `load_conversation` or `persist_conversation` |
| **Unbounded message array** | A long conversation produces a huge MongoDB document |
| **No compaction** | Messages are never summarized or pruned |
| **Secret leak** | The `.env` file contains a real OpenRouter API key (it's pushed to the repo) |

### Recommendations

1. **Add a `typing.Annotated` in-memory store** for dev/testing:
   ```python
   # app/database/memory.py
   _store: dict[str, dict] = {}

   async def get_conversation(session_id: str):
       return _store.get(session_id)
   ```
   Fall back to this when MongoDB is unavailable or when `ENVIRONMENT_NAME=dev`.

2. **Add TTL index** on `conversations.updated_at` to auto-prune conversations older than 7 days:
   ```python
   await db.conversations.create_index("updated_at", expireAfterSeconds=604800)
   ```

3. **Cap messages at N** — Keep only the last 50 messages per conversation to bound document size.

4. **Move the `.env` API key** — The `.env` file in the repo root contains a real-looking OpenRouter API key (`sk-or-v1-...`). This should be revoked and the `.env` added to `.gitignore` (it's already gitignored, but the key in the file may have been committed in the past). Actually, `.gitignore` has `.env` but the file is present in the repo listing — check if it was committed. The presence of the file but `gitignore` with `.env` suggests it may have been committed before adding to gitignore.

---

## 8. Future-Readiness

| Future feature | Current architecture support | What would need to change |
|---------------|------------------------------|--------------------------|
| **Voice interface** | ❌ Not supported | Need SSE streaming or WebSocket. Graph nodes are already async, but `generate_response` (LLM call) is the streaming bottleneck. LangGraph supports streaming with `.astream_events()`. |
| **Multilingual support** | ⚠️ Partial | `classify_intent` is English-only. Would need either ML-based intent classification or localized regex. The LLM already handles multilingual responses naturally. |
| **Loyalty points** | ✅ Easy | Add a `loyalty` field to `Context`, a new node or data fetch for loyalty API, and an `apply_loyalty` action type. |
| **Table mapping** | ✅ Easy | Add `table_id` to `Context` and `ChatRequest`. REST endpoint already accepts arbitrary session data. |
| **POS integration** | ✅ Already partially done | Orders POST to cafe-01 which presumably reaches POS. Real-time inventory would need WebSocket from cafe-01 or SSE from this service. |
| **Image-based browsing** | ❌ Requires new infrastructure | Would need image upload endpoint, image classification service or vision-capable LLM, and storing image->item mappings. |

### LangGraph-specific future concerns

- **Conditional edges**: The current graph is a linear chain (node1→node2→...→END). Future features (e.g., "ask clarifying question and loop back") would need conditional edges and cycles. LangGraph supports this natively, but the current graph structure would need to change.
- **Parallel execution**: Nodes like `fetch_data` could call multiple APIs in parallel (products + daily-menu + orders). The current code does them sequentially. Switching to `asyncio.gather` is straightforward and doesn't require graph changes.
- **Streaming**: Users asking "where's my food?" could benefit from a streaming event that polls the order status. This would require SSE from the router layer and possibly a sub-graph.

---

## 9. Code Quality — Anti-Patterns and Duplication

### Anti-patterns

| Pattern | Location | Issue |
|---------|----------|-------|
| **Sequential await instead of gather** | `graph.py:96-131` | `get_daily_menu()`, then `get_all_menu_items()`, then `get_active_offers()` — all independent but called sequentially |
| **N+1 queries** | `graph.py:186-188` | For each item in `confirm_order`, a separate HTTP GET. Items already exist in `state.data["items"]`. |
| **Client-side filtering instead of server-side** | `order_service.py:33-36`, `40-42` | `get_order_by_id` and `get_orders_by_session` fetch 200 orders and filter in Python. cafe-01 API likely supports query params. |
| **Bare except** | `order_service.py:53` | `except Exception: return None` swallows timeouts, connection errors, etc. |
| **Unnecessary full fetch** | `menu_service.py:33-36` | `get_menu_items_by_ids` fetches ALL products (limit=200) then filters by ID set. Inefficient for large menus. |
| **Hardcoded limits** | `menu_service.py:34`, `order_service.py:33,41` | `limit=200` is arbitrary. Should be configurable or use pagination. |
| **Type confusion** | Throughout | `data` in `AgentState` is `dict` with intent-dependent shape. The `conversation` field is a raw MongoDB dict, not a `Conversation` model. |

### Duplication

| Duplicate | Locations | Notes |
|-----------|-----------|-------|
| `get_daily_menu()` call path | `api_client.py:53-62` (raw), `offer_service.py:4` (via `get_daily_menu_offers`) | `get_active_offers()` → `get_daily_menu_offers()` → `get_daily_menu()`. The chain is fine but `offer_service` calls `get_daily_menu()` again even though `fetch_data` already has it in `data`. |
| Product ID → name mapping | `graph.py:107,120,127` | Done in each intent branch separately. Could be done once after the daily menu fetch. |
| `_normalize()` in menu router | `routers/menu.py:13-24` | Re-maps cafe-01 field names (camelCase) to Python field names (snake_case). This duplication suggests the models should handle aliasing. |

---

## Concrete Improvement Recommendations (Priority-Ordered)

### Phase 1 — Fix data flow and resilience (Highest priority)

| # | Change | Files | Effort |
|---|--------|-------|--------|
| 1 | **Parallelize fetch_data** — use `asyncio.gather` for independent API calls | `app/agent/graph.py:96-131` | Small |
| 2 | **Stop fetching daily menu for `inquire` intent** | `app/agent/graph.py:96-102` | Small |
| 3 | **Reuse product lookup in execute_actions** — pass `data["items"]` through state to avoid N+1 | `app/agent/graph.py:184-201` | Medium |
| 4 | **Wrap fetch_data in try/except** — return partial data on failure instead of crashing | `app/agent/graph.py:91-139` | Small |
| 5 | **Add in-memory conversation fallback** for when MongoDB is unreachable | New: `app/database/memory.py`, modify `app/agent/graph.py` | Medium |
| 6 | **Replace bare `except` in order_service** | `app/services/order_service.py:53` | Small |

### Phase 2 — Extract and simplify (Medium priority)

| # | Change | Files | Effort |
|---|--------|-------|--------|
| 7 | **Extract LLM provider** into `app/llm/` package with abstract base class | New: `app/llm/base.py`, `app/llm/openai_provider.py`, `app/llm/mock_provider.py`, `app/llm/factory.py`; modify `app/agent/graph.py` | Medium |
| 8 | **Remove dead code** — `extract_tags()`, `get_menu_items_by_ids()`, `get_offer_by_id()`, unused imports, unreachable fallback | `app/agent/intent_classifier.py`, `app/services/menu_service.py`, `app/services/offer_service.py`, `app/agent/recommender.py`, `app/agent/graph.py:358` | Small |
| 9 | **Add conversation history to prompt** — thread last N messages into the LLM prompt so it has memory | `app/agent/prompt_builder.py:16` | Medium |

### Phase 3 — Caching and session management (Medium priority)

| # | Change | Files | Effort |
|---|--------|-------|--------|
| 10 | **Add TTL cache for products and daily menu** | New: `app/services/cache.py`; modify `app/services/menu_service.py`, `app/services/api_client.py` | Medium |
| 11 | **Add TTL index on conversations** and cap message array at N | `app/database/mongodb.py`, `app/agent/graph.py` | Small |
| 12 | **Make `limit=200` configurable** or use pagination for API calls | `app/services/menu_service.py`, `app/services/order_service.py` | Small |

### Phase 4 — Test coverage (Ongoing, but start now)

| # | Change | Files | Effort |
|---|--------|-------|--------|
| 13 | **Add tests for `execute_actions`** — add_item, remove_item, confirm_order, apply_offer, update_prefs | `tests/test_graph_pipeline.py` | Medium |
| 14 | **Add tests for API failure paths** — timeouts, 500s, connection errors | `tests/test_api_client.py` | Medium |
| 15 | **Add tests for `fetch_data` by intent** — verify correct data shape for browse vs recommend vs order vs inquire | `tests/test_graph_pipeline.py` | Medium |
| 16 | **Add tests for off-topic classification** | `tests/test_intent_classifier.py` | Small |
| 17 | **Add tests for `update_order_status`** | New: `tests/test_order_service.py` | Small |
| 18 | **Add test verifying no N+1 in confirm_order** | `tests/test_graph_pipeline.py` | Medium |

---

## Build Sequence for Recommendations

```
Phase 1 (Resilience)
  └── 1. Parallelize fetch_data (1 hour)
  └── 2. Stop fetching daily menu for inquire (30 min)
  └── 3. Reuse product lookup in execute_actions (2 hours)
  └── 4. Wrap fetch_data in try/except (1 hour)
  └── 5. In-memory MongoDB fallback (2 hours)
  └── 6. Fix bare except (30 min)

Phase 2 (Cleanup)
  └── 7. Extract LLM provider (3 hours)
  └── 8. Remove dead code (1 hour)
  └── 9. Add conversation history to prompt (2 hours)

Phase 3 (Performance)
  └── 10. TTL cache for products/daily-menu (2 hours)
  └── 11. TTL index + message cap (1 hour)
  └── 12. Configurable pagination (30 min)

Phase 4 (Testing) — parallel with Phases 1-3
  └── 13. execute_actions tests (2 hours)
  └── 14. API failure tests (1 hour)
  └── 15. fetch_data intent tests (1 hour)
  └── 16. Off-topic classification tests (30 min)
  └── 17. order_service tests (1 hour)
  └── 18. N+1 verification test (1 hour)
```
