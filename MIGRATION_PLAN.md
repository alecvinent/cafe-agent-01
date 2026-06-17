# Migration Plan — Cafe Agent Implementation

> **Review date**: 2026-06-17
> **Base revision**: `main` (0 commits — fresh repository)
> **Source of truth**: `ARCHITECTURE.md` verified against actual source files in `app/`, `tests/`, and project root.

---

## Verification Summary

Every claim in `ARCHITECTURE.md` was checked against the actual source code. Below are the confirmed findings and corrections.

### ✅ Confirmed Findings (accurate)

| Finding | File | Verified |
|---------|------|----------|
| Module boundaries match codebase layout | All | ✅ |
| One-way dependency direction (no circular imports) | All | ✅ |
| Thin routers (agent: 29, menu: 50, orders: 43 lines) | `app/routers/*.py` | ✅ |
| LLM provider inline in `graph.py` (no abstraction) | `app/agent/graph.py:233-358` | ✅ |
| Dead import `get_active_offers` in recommender | `app/agent/recommender.py:2` | ✅ — imported but unused |
| `get_menu_items_by_ids()` never called | `app/services/menu_service.py:33-36` | ✅ — dead code |
| `get_offer_by_id()` never called | `app/services/offer_service.py:20-25` | ✅ — dead code |
| Fragile fallback `__wrapped__` at line 358 | `app/agent/graph.py:358` | ✅ — would crash if reached |
| Daily menu fetched for ALL intents (including inquire) | `app/agent/graph.py:96` | ✅ |
| Conversation history NOT in prompt | `app/agent/prompt_builder.py:27-28` | ✅ |
| N+1 in `confirm_order` | `app/agent/graph.py:186-188` | ✅ |
| Product lookup map exists in `data.items` but not reused | `app/agent/graph.py:107,120,127,186` | ✅ |
| Orders fetched then filtered in Python | `app/services/order_service.py:40-42` | ✅ |
| Bare `except Exception` in order_service | `app/services/order_service.py:53` | ✅ |
| Sequential awaits instead of `asyncio.gather` | `app/agent/graph.py:96-131` | ✅ |
| Client-side filtering, hardcoded `limit=200` | `app/services/menu_service.py:34`, `order_service.py:33,41` | ✅ |
| `_normalize()` duplication in menu router | `app/routers/menu.py:13-24` | ✅ |
| No TTL index or message cap on conversations | `app/database/mongodb.py` | ✅ |
| No in-memory fallback for MongoDB | `app/database/` | ✅ |
| `.env` contains real OpenRouter API key (gitignored) | `.env:17` | ✅ — `sk-or-v1-...` |
| No tests for `execute_actions` node | `tests/test_graph_pipeline.py` | ✅ — missing entirely |
| No tests for API failure paths (timeout, 500) | `tests/test_api_client.py` | ✅ |
| No `test_offer_service.py` or `test_order_service.py` | `tests/` | ✅ |
| No off-topic classification test | `tests/test_intent_classifier.py` | ✅ |
| No `fetch_data`-by-intent tests | `tests/test_graph_pipeline.py` | ✅ |

### ⚠️ Findings That Need Correction

| Claim in ARCHITECTURE.md | Actual | Correction |
|--------------------------|--------|------------|
| `extract_tags()` "never called anywhere in the project" | Called in `tests/test_intent_classifier.py:36` | It's never called in **production** code, but IS used in tests. |
| `routers/menu.py:13-24` "re-maps camelCase to snake_case" | Maps `id→_id`, `image→image_url`, `createdAt→created_at` | Not purely camelCase→snake_case; the mapping is between cafe-01 API field names and Pydantic field aliases. |
| `connect_db()` "awaited but ignored if it fails" | `connect_db()` creates indexes synchronously after client init; failure at startup WILL crash the app | The doc understates the risk — it would crash startup, not silently continue. |
| `test_recommender.py: 4 tests` | 6 test methods | Two extra tests for `get_all_menu_items` (from menu_service) are also in this file. |
| `order_agent.py: 2 tests` | `test_agent.py` has 5 methods (3 active, 2 integration-skipped) | The 2-count only counts non-skipped tests; the file also tests graph structure. |
| `.env` "may have been committed in the past" | Git has 0 commits | Never committed (repo is fresh). Risk is hypothetical. |
| `menu_service.py: 3 tests` | Tests live in `test_recommender.py` (3 methods), not a dedicated file | Coverage attribution is correct; file location is wrong. |

### 🔍 Issues MISSED by ARCHITECTURE.md

| Issue | Location | Description |
|-------|----------|-------------|
| **`environment_name` setting unused** | `app/config.py:23` | Setting is defined but never referenced anywhere in code |
| **`LOCALE_CODE` in `.env` unused** | `.env:7` | Environment variable is never read by the application |
| **`dev.env` contains real MongoDB credentials** | `dev.env:2` | `mongodb+srv://dev_user:...@dev.xd7olap.mongodb.net/` — real Atlas connection string with password |
| **Settings only load `.env`** | `app/config.py:10` | `env_file=".env"` hardcoded; `dev.env`/`prod.env` are ignored despite existing |
| **No `.env.example`** | Project root | Missing template for onboarding new developers |
| **Broken test: category filter** | `tests/test_recommender.py:20-29` | `test_get_all_menu_items_filters_by_category` mocks `get_products` without server-side filtering; expects 2 items from a category-filtered call but mock returns all items unfiltered |
| **Local import of `settings`** | `app/agent/graph.py:152,320` | `settings` is imported *inside* `generate_response` and `_call_llm` instead of at module top — works but is a code smell and makes patching fragile |
| **Missing tests for `_enrich_daily_menu`** | `app/agent/graph.py:75-88` | Pure function with no dedicated test coverage |
| **`MenuItemOut` uses alias `_id`** | `app/models/menu.py:43` | `id: str = Field(alias="_id")` means cafe-01 response must include `_id` field, but `_normalize()` in menu router sets `_id` from `id` — demonstrates confusion about the data contract |
| **No error handling in `execute_actions`** | `app/agent/graph.py:184-201` | `confirm_order` calls `create_order()` which calls `raise_for_status()` — if cafe-01 is down during order creation, the entire pipeline crashes |

---

## Migration Plan — Step by Step

### Dependency Graph

```
Phase 0 (PR #0): Audit
  │
  ├── Phase 1 (PR #1–#6): Data Flow & Resilience
  │     ├── PR #1   Parallelize fetch_data + stop daily menu for inquire
  │     ├── PR #2   Reuse product lookup in execute_actions (fix N+1)
  │     ├── PR #3   Wrap fetch_data in try/except
  │     ├── PR #4   In-memory MongoDB fallback
  │     └── PR #5   Fix bare except in order_service + error handling
  │
  ├── Phase 2 (PR #6–#8): Code Cleanup (can parallelize within phase)
  │     ├── PR #6   Extract LLM provider abstraction (app/llm/)
  │     ├── PR #7   Remove dead code + fix unreachable fallback
  │     └── PR #8   Add conversation history to prompt
  │
  ├── Phase 3 (PR #9–#11): Caching & Session Management
  │     ├── PR #9   TTL cache for products & daily menu
  │     ├── PR #10  TTL index on conversations + message cap
  │     └── PR #11  Configurable pagination + env file loading
  │
  └── Phase 4 (PR #12–#17): Test Coverage (parallel with Phases 1-3)
        ├── PR #12  execute_actions tests
        ├── PR #13  API failure path tests
        ├── PR #14  fetch_data-by-intent + _enrich_daily_menu tests
        ├── PR #15  Off-topic + edge case tests
        ├── PR #16  order_service + offer_service tests
        └── PR #17  N+1 verification + concurrent session tests
```

---

## Phase 0 — Audit Fixes

### PR #0: Correct ARCHITECTURE.md Inaccuracies

**Files to modify:**
- `ARCHITECTURE.md` — correct the following inaccuracies:
  1. Line 36: `extract_tags()` IS called in tests — change to "never called in **production** code"
  2. Section 5 test counts: correct test_recommender.py to 6 tests, test_agent.py to 5 methods
  3. Section 3: clarify that `connect_db()` failure crashes startup (not silently ignored)
  4. Section 7: remove ".env may have been committed" (0 commits)
  5. Section 9: clarify `_normalize` mapping (between cafe-01 field names and Pydantic aliases, not simply camelCase→snake_case)

**Also add to ARCHITECTURE.md:**
- Add missing issues: unused `environment_name`, `LOCALE_CODE`, `dev.env` credentials, broken test, local imports of `settings`

**Test expectations:** No code changes — existing tests must all pass unchanged.

**Dependencies:** None (can go first).

**Risk:** None. Documentation-only change.

---

## Phase 1 — Data Flow & Resilience

### PR #1: Parallelize fetch_data + Stop Daily Menu for Inquire

**Files to modify:**
- `app/agent/graph.py`

**What to change:**

1. **Parallelize independent API calls** in `fetch_data` (lines 96–131):
   ```python
   # Before (sequential):
   daily_menu_data = await get_daily_menu()
   if intent == "browse":
       items = await get_all_menu_items()       # sequential
       offers = await get_active_offers()        # sequential after items

   # After (parallel):
   daily_menu_task = asyncio.create_task(get_daily_menu()) if intent != "inquire" else None

   if intent == "browse":
       items_task = asyncio.create_task(get_all_menu_items())
       offers_task = asyncio.create_task(get_active_offers())
       items, offers = await asyncio.gather(items_task, offers_task)

   elif intent == "recommend":
       # build_recommendation_context already calls get_all_menu_items + get_offers_for_items
       # Still parallelize daily_menu with the recommendation context
       rec_task = asyncio.create_task(build_recommendation_context(...))
       daily_menu_data = await daily_menu_task if daily_menu_task else None
       data = await rec_task
       # enrich daily_menu after

   elif intent == "order":
       items_task = asyncio.create_task(get_all_menu_items())
       offers_task = asyncio.create_task(get_active_offers())
       items, offers = await asyncio.gather(items_task, offers_task)

   elif intent == "inquire":
       orders = await get_orders_by_session(state["session_id"])
       data = {"orders": orders}  # NO daily_menu fetched
   ```

2. **Stop fetching daily menu for `inquire` intent** — move `get_daily_menu()` inside the non-inquire branches. The daily menu date is only relevant for browse/recommend/order. For inquire, set `data["daily_menu_date"] = None`.

3. **Add `asyncio` import** at top of file if not present.

**Test expectations:**
- All existing tests in `test_graph_pipeline.py` pass
- `test_classify_intent` still correctly classifies intents
- `test_load_conversation_creates_new` still returns 2 messages
- Manual verification: mock traces show parallel (not sequential) calls

**Dependencies:** None (standalone change).

**Risk:** Low. `asyncio.gather` will fail-fast on any exception — same behavior as sequential awaits. Add `return_exceptions=True` as a safety measure:
```python
items, offers = await asyncio.gather(items_task, offers_task, return_exceptions=True)
if isinstance(items, Exception): ...
```

**Rollback:** Revert the parallelization; keep the daily-menu removal.

---

### PR #2: Reuse Product Lookup in execute_actions (Fix N+1)

**Files to modify:**
- `app/agent/graph.py`

**What to change:**

1. **Store product_map in state.data** during `fetch_data`. Currently, each intent branch builds `product_map` locally (lines 107, 120, 127) but never persists it. Change each branch to store the map:
   ```python
   # In browse intent branch (line 108):
   data = {
       "items": items,
       "offers": offers,
       "product_map": {i.get("_id"): i for i in items},  # NEW
       "daily_menu": enriched,
       "daily_menu_date": daily_menu_date,
   }
   ```

2. **Modify `execute_actions` `confirm_order` branch** (lines 184–201) to use the product map:
   ```python
   elif t == "confirm_order":
       product_map = state["data"].get("product_map", {})
       order_items = []
       for item_id in context.selected_items:
           item = product_map.get(item_id)
           if not item:
               item = await get_menu_item_by_id(item_id)  # fallback
           if item:
               order_items.append({...})
   ```

**Test expectations:**
- Existing pipeline tests pass
- New test: `test_confirm_order_uses_product_map` — assert `get_menu_item_by_id` is NOT called when item exists in product_map
- New test: `test_confirm_order_fallback` — assert fallback call happens when item NOT in map

**Dependencies:** PR #1 (parallelize) modifies same function; merge first, then apply this.

**Risk:** Medium. If `data["items"]` has different ID formats than `context.selected_items`, the lookup could silently miss. Verify that `data["items"]` uses `_id` keys while `selected_items` stores the same `_id` values. Currently `add_item` stores `menu_item_id` from the LLM action, which should match `_id`.

**Rollback:** Remove product_map from data dict; restore the `for`-loop with individual HTTP calls.

---

### PR #3: Wrap fetch_data in try/except

**Files to modify:**
- `app/agent/graph.py`

**What to change:**

1. **Wrap the `fetch_data` function body** in a try/except block:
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

2. **Update `generate_response`** to handle partial data. The LLM prompt builder already accepts empty lists, so it won't crash. Add a fallback message:
   ```python
   if data.get("api_error"):
       prompt += f"\n\nNote: Some data could not be fetched: {data['api_error']}\n"
       prompt += "Work with whatever data is available."
   ```

3. **Update `_mock_llm_response`** to handle partial data gracefully (it already does — `items` defaults to `[]`).

**Test expectations:**
- Existing tests pass (they mock all services, so no API errors)
- New test: `test_fetch_data_recovers_from_api_error` — mock `get_daily_menu` to raise, assert `data["api_error"]` is set
- New test: `test_generate_response_with_partial_data` — assert prompt builds even with empty items/offers

**Dependencies:** PR #1 (parallelize fetch_data) — merge first to minimize merge conflicts.

**Risk:** Low. The try/except prevents 500s but could mask bugs during development. Use `logger.exception` for visibility. Consider making the catch configurable or only active in production.

**Rollback:** Remove the try/except block.

---

### PR #4: In-Memory MongoDB Fallback

**Files to create:**
- `app/database/memory.py` — in-memory conversation store

**Files to modify:**
- `app/database/mongodb.py` — add fallback detection
- `app/agent/graph.py` — use fallback when MongoDB unavailable

**What to change:**

1. **Create `app/database/memory.py`:**
   ```python
   """In-memory fallback for conversation persistence when MongoDB is unavailable."""

   _store: dict[str, dict] = {}

   async def get_memory_conversation(session_id: str) -> dict | None:
       return _store.get(session_id)

   async def save_memory_conversation(session_id: str, conv: dict):
       _store[session_id] = conv

   async def delete_memory_conversation(session_id: str):
       _store.pop(session_id, None)

   async def memory_fallback_active() -> bool:
       return bool(_store)  # or track via a flag
   ```

2. **Modify `load_conversation` in `graph.py`:**
   ```python
   async def load_conversation(state: AgentState) -> dict:
       try:
           db = get_db()
           conv = await db.conversations.find_one({"session_id": state["session_id"]})
           if not conv:
               conv = { ... }
               await db.conversations.insert_one(conv)
           return {"conversation": conv}
       except Exception as e:
           logger.warning("MongoDB unavailable, using in-memory fallback: %s", e)
           conv = await get_memory_conversation(state["session_id"])
           if not conv:
               conv = {
                   "session_id": state["session_id"],
                   "messages": [],
                   "context": Context().model_dump(),
                   "created_at": datetime.utcnow(),
                   "updated_at": datetime.utcnow(),
               }
               await save_memory_conversation(state["session_id"], conv)
           return {"conversation": conv}
   ```

3. **Modify `persist_conversation` similarly** to fall back to in-memory store.

**Test expectations:**
- Existing tests pass (they mock `get_db` already)
- New test: `test_load_conversation_fallback_on_db_error` — mock `get_db` to raise, assert in-memory store is used
- New test: `test_persist_conversation_fallback_on_db_error` — same for persist
- New test: `test_conversation_persists_across_calls_with_fallback` — verify continuity

**Dependencies:** None. This is independent of other Phase 1 changes.

**Risk:** Low. In-memory store is lost on restart, but that's acceptable for fallback. Add a `MAX_MEMORY_CONVERSATIONS` setting (default 100) to prevent unbounded memory growth.

**Rollback:** Remove the try/except fallback from graph.py; delete memory.py.

---

### PR #5: Fix Bare except + Add Resilience

**Files to modify:**
- `app/services/order_service.py`
- (Optionally) `app/agent/graph.py` — wrap `execute_actions` too

**What to change:**

1. **Replace the bare `except` in `order_service.py:53`:**
   ```python
   # Before:
   except Exception:
       return None

   # After:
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
   Add `import logging` and `logger = logging.getLogger(__name__)` at the top.

2. **Add similar exception handling** to `execute_actions` in `graph.py` for the `confirm_order` branch:
   ```python
   elif t == "confirm_order":
       try:
           ... existing logic ...
       except Exception as e:
           logger.error("Failed to confirm order: %s", e, exc_info=True)
           # Re-raise or set an error state for the user
           context.last_error = f"Order confirmation failed: {str(e)}"
   ```

3. **Add `last_error` field** to `Context` model in `app/models/conversation.py`:
   ```python
   class Context(BaseModel):
       # ... existing fields ...
       last_error: Optional[str] = None
   ```

**Test expectations:**
- Existing tests pass
- New test: `test_update_order_status_http_error` — mock `client.put` to raise `HTTPStatusError`, assert returns `None`
- New test: `test_update_order_status_timeout` — mock to raise `TimeoutException`, assert returns `None`
- New test: `test_execute_actions_confirm_order_handles_failure` — assert `context.last_error` is set

**Dependencies:** PR #3 (try/except in fetch_data) for consistency, but can be PR #3's sibling.

**Risk:** Low. Catching specific exceptions is always safer than bare `except`.

**Rollback:** Revert to bare `except Exception`.

---

## Phase 2 — Code Cleanup

### PR #6: Extract LLM Provider Abstraction

**Files to create:**
- `app/llm/__init__.py` — exports `get_llm()`
- `app/llm/base.py` — abstract base class
- `app/llm/openai_provider.py` — OpenAI/OpenRouter implementation
- `app/llm/anthropic_provider.py` — Anthropic implementation
- `app/llm/mock_provider.py` — mock implementation (replaces `_mock_llm_response`)
- `app/llm/factory.py` — creates provider from settings

**Files to modify:**
- `app/agent/graph.py` — replace inline LLM logic with provider call
- (Optional) `app/agent/__init__.py` — export new providers if needed

**What to change:**

1. **Create `app/llm/base.py`:**
   ```python
   from abc import ABC, abstractmethod

   class LLMProvider(ABC):
       @abstractmethod
       async def generate(self, prompt: str, context: dict | None = None) -> str:
           ...
   ```

2. **Create `app/llm/mock_provider.py`:**
   ```python
   from app.llm.base import LLMProvider

   class MockProvider(LLMProvider):
       async def generate(self, prompt: str, context: dict | None = None) -> str:
           # Return simple JSON response — no more 80-line mock
           return '{"reply": "I\'m running in mock mode. How can I help you?", "actions": []}'
   ```
   ⚠️ **Note**: The current `_mock_llm_response` has per-intent logic (browse, recommend, order, inquire). The new MockProvider should either (a) return a simple generic response and let the prompt-building handle detail, or (b) accept intent as a parameter. Option (a) is preferred — the mock should be as simple as possible.

3. **Create `app/llm/openai_provider.py`:**
   ```python
   from openai import AsyncOpenAI
   from app.config import settings
   from app.llm.base import LLMProvider

   class OpenAIProvider(LLMProvider):
       def __init__(self):
           self.client = AsyncOpenAI(api_key=settings.llm_api_key)
           self.model = settings.llm_model

       async def generate(self, prompt: str, context: dict | None = None) -> str:
           resp = await self.client.chat.completions.create(
               model=self.model,
               messages=[{"role": "user", "content": prompt}],
               temperature=0.3,
           )
           return resp.choices[0].message.content or ""

   class OpenRouterProvider(OpenAIProvider):
       def __init__(self):
           self.client = AsyncOpenAI(
               api_key=settings.openrouter_api_key,
               base_url="https://openrouter.ai/api/v1",
           )
           self.model = settings.ai_model
   ```

4. **Create `app/llm/factory.py`:**
   ```python
   from app.config import settings
   from app.llm.base import LLMProvider
   from app.llm.mock_provider import MockProvider
   from app.llm.openai_provider import OpenAIProvider, OpenRouterProvider
   from app.llm.anthropic_provider import AnthropicProvider

   _provider: LLMProvider | None = None

   def get_llm() -> LLMProvider:
       global _provider
       if _provider is None:
           match settings.llm_provider:
               case "openrouter":
                   _provider = OpenRouterProvider()
               case "openai":
                   _provider = OpenAIProvider()
               case "anthropic":
                   _provider = AnthropicProvider()
               case "mock" | _:
                   _provider = MockProvider()
       return _provider
   ```

5. **Modify `app/agent/graph.py` `generate_response`:**
   ```python
   from app.llm.factory import get_llm

   async def generate_response(state: AgentState) -> dict:
       context = Context(**state["context"])
       data = state["data"]
       prompt = build_prompt(context, state["message"], data)

       provider = get_llm()
       raw = await provider.generate(prompt, context=state["context"])

       reply, actions = parse_llm_response(raw)
       return {"raw_response": raw, "reply": reply, "actions": actions}
   ```
   Then **delete** `_call_llm()` and `_mock_llm_response()` from graph.py entirely.

**Test expectations:**
- All existing tests pass
- New test: `test_openai_provider_generate` — mock `AsyncOpenAI`, assert response formatted correctly
- New test: `test_mock_provider_returns_valid_json` — verify JSON response
- New test: `test_factory_returns_correct_provider` — test each provider type
- Pipeline tests that used the mock must still work (since `get_llm()` returns `MockProvider` when `LLM_PROVIDER=mock`)

**Dependencies:** None. Independent of Phase 1.

**Risk:** Medium. The old `_mock_llm_response` had per-intent behavior that tests may rely on. The new mock is simpler. If existing pipeline tests break because the mock response is too generic, consider making `MockProvider` accept an optional intent hint.

**Rollback:** Restore `_call_llm` and `_mock_llm_response` in graph.py; delete `app/llm/`.

---

### PR #7: Remove Dead Code

**Files to modify:**
- `app/agent/intent_classifier.py` — leave `extract_tags()` but document as unused in production (it's used in tests), or move to test utilities
- `app/services/menu_service.py` — delete `get_menu_items_by_ids()` (lines 33-36)
- `app/services/offer_service.py` — delete `get_offer_by_id()` (lines 20-25)
- `app/agent/recommender.py` — remove unused import of `get_active_offers` (line 2)
- `app/agent/graph.py` — remove unreachable fallback at line 358

**What to change:**

1. **`app/services/menu_service.py`**: Remove the entire `get_menu_items_by_ids` function (lines 33-36).

2. **`app/services/offer_service.py`**: Remove the entire `get_offer_by_id` function (lines 20-25).

3. **`app/agent/recommender.py`**: Change line 2 from:
   ```python
   from app.services.offer_service import get_active_offers, get_offers_for_items
   ```
   to:
   ```python
   from app.services.offer_service import get_offers_for_items
   ```

4. **`app/agent/graph.py`**: Remove lines 356-358 (the `return _mock_llm_response.__wrapped__({})` fallback). If doing PR #6 first, this function is already deleted. If doing this standalone, change `_call_llm` to raise a clear error instead:
   ```python
   raise ValueError(f"Unknown LLM provider: {settings.llm_provider}")
   ```

5. **`app/agent/intent_classifier.py`**: Either (a) keep `extract_tags` but add a comment `# Used in tests only`, or (b) move it to a test utility module. Option (a) is simpler.

**Test expectations:**
- Existing tests pass
- If `extract_tags` is removed from `intent_classifier.py`, update `tests/test_intent_classifier.py` to import from the new location

**Dependencies:** PR #6 makes the graph.py change cleaner (since `_mock_llm_response` won't exist anymore).

**Risk:** Low. All removed code is provably dead.

**Rollback:** Restore deleted functions.

---

### PR #8: Add Conversation History to Prompt

**Files to modify:**
- `app/agent/prompt_builder.py`
- `app/agent/graph.py`

**What to change:**

1. **Modify `build_prompt` signature** to accept optional messages:
   ```python
   def build_prompt(
       context: Context, message: str, data: dict,
       messages: list[dict] | None = None,  # NEW
   ) -> str:
   ```

2. **Add conversation history section** to the prompt (between context and menu items):
   ```python
   conversation_history = ""
   if messages:
       # Take last N messages (10 = 5 exchanges)
       recent = messages[-10:]
       history_lines = []
       for msg in recent:
           role = msg.get("role", "unknown")
           content = msg.get("content", "")
           history_lines.append(f"{role}: {content}")
       if history_lines:
           conversation_history = "\nRecent conversation:\n" + "\n".join(history_lines) + "\n"

   return f"""System: ... {context_json}
   {conversation_history}
   Available menu items: ...
   """
   ```

3. **Update `generate_response`** in `graph.py` to pass conversation messages:
   ```python
   prompt = build_prompt(
       context, state["message"], data,
       messages=state["conversation"].get("messages", []),
   )
   ```

**Test expectations:**
- Existing tests pass (they pass no `messages` argument)
- New test: `test_build_prompt_includes_history` — assert recent messages appear in prompt
- New test: `test_build_prompt_caps_history_at_10` — verify only last 10 messages
- Integration test: full pipeline with 2+ turns shows history in prompt

**Dependencies:** None, but if PR #4 (MongoDB fallback) is done, the conversation format is already consistent.

**Risk:** Low. The history section is non-disruptive — the LLM will see it and can use it for context. Larger prompts = more tokens = higher cost. Cap at 10 messages.

**Rollback:** Remove the messages parameter and the history section.

---

## Phase 3 — Caching & Session Management

### PR #9: TTL Cache for Products and Daily Menu

**Files to create:**
- `app/services/cache.py` — simple in-memory TTL cache

**Files to modify:**
- `app/services/menu_service.py` — wrap `get_all_menu_items`
- `app/services/api_client.py` — wrap `get_daily_menu`

**What to change:**

1. **Create `app/services/cache.py`:**
   ```python
   import time
   from collections import OrderedDict
   from typing import Callable, Awaitable, TypeVar

   T = TypeVar("T")

   _cache: OrderedDict[str, dict] = OrderedDict()
   _default_ttl = 120  # 2 minutes

   async def cached(
       key: str,
       fn: Callable[..., Awaitable[T]],
       ttl: int = _default_ttl,
       *args, **kwargs,
   ) -> T:
       now = time.monotonic()
       if key in _cache and _cache[key]["expires"] > now:
           return _cache[key]["value"]
       value = await fn(*args, **kwargs)
       _cache[key] = {"value": value, "expires": now + ttl}
       # LRU eviction: keep max 100 entries
       if len(_cache) > 100:
           _cache.popitem(last=False)
       return value

   def invalidate_cache(key: str | None = None):
       """Clear cache for a specific key, or all keys."""
       if key:
           _cache.pop(key, None)
       else:
           _cache.clear()
   ```

2. **Modify `app/services/menu_service.py`:**
   ```python
   from app.services.cache import cached

   async def get_all_menu_items(...) -> list[dict]:
       # Build cache key from all filter params
       cache_key = f"menu:{category}:{tag}:{max_price}:{search}"
       return await cached(cache_key, get_products, category=category, search=search)
   ```
   ⚠️ **Note**: `tag` and `max_price` filtering happens in-python. The cached value should be the raw products, then filter locally. Either cache the raw product list and apply filters afterwards, or cache per-filter combination. The latter is simpler but uses more memory.

   **Better approach**: Cache `get_products()` without filters, then apply tag/max_price filtering on the cached result:
   ```python
   async def get_all_menu_items(...):
       # Cache the unfiltered product list
       items = await cached("menu:all", get_products, ttl=120)
       # Apply filters in Python
       if tag:
           items = [i for i in items if tag in [t.lower() for t in i.get("tags", [])]]
       if max_price is not None:
           items = [i for i in items if i.get("price", 0) <= max_price]
       return items
   ```

3. **Modify `app/services/api_client.py` — wrap `get_daily_menu`:**
   ```python
   from app.services.cache import cached

   async def get_daily_menu(date: str | None = None) -> dict | None:
       cache_key = f"daily_menu:{date or 'today'}"
       return await cached(cache_key, _get_daily_menu_raw, ttl=120, date=date)

   async def _get_daily_menu_raw(date: str | None = None) -> dict | None:
       client = _get_client()
       # ... existing logic ...
   ```

**Test expectations:**
- Existing tests pass (they mock `get_products` and `get_daily_menu`, bypassing cache)
- New test: `test_cache_hit_returns_cached_value` — call twice, assert `_get_daily_menu_raw` called once
- New test: `test_cache_ttl_expiry` — mock `time.monotonic`, assert re-fetch after TTL
- New test: `test_cache_invalidate` — call, invalidate, call again, assert re-fetch

**Dependencies:** None. But for safety, the cache TTL should be configurable via settings.

**Risk:** Low. Cache is keyed by parameters. Stale data is the main risk — 120s TTL means at most 2 minutes of staleness. For a cafe menu, this is safe.

**Rollback:** Remove `cached()` calls; delete `cache.py`.

---

### PR #10: TTL Index on Conversations + Message Cap

**Files to modify:**
- `app/database/mongodb.py`
- `app/agent/graph.py`

**What to change:**

1. **Add TTL index in `mongodb.py:connect_db()`:**
   ```python
   from pymongo import ASCENDING

   async def connect_db():
       global client
       client = AsyncIOMotorClient(settings.mongo_url)
       db = client[settings.db_name]

       # ... existing indexes ...

       # TTL index: auto-delete conversations older than 7 days
       await db.conversations.create_index(
           [("updated_at", ASCENDING)],
           expireAfterSeconds=604800,  # 7 days
       )
   ```

2. **Cap messages in `persist_conversation`** in `graph.py`:
   ```python
   MAX_MESSAGES = 50

   async def persist_conversation(state: AgentState) -> dict:
       db = get_db()
       conv = state["conversation"]

       conv["messages"].append(Message(role="user", content=state["message"]).model_dump())
       conv["messages"].append(Message(role="agent", content=state["reply"]).model_dump())

       # Trim to last MAX_MESSAGES
       if len(conv["messages"]) > MAX_MESSAGES:
           conv["messages"] = conv["messages"][-MAX_MESSAGES:]

       conv["context"] = state["context"]
       conv["updated_at"] = datetime.utcnow()

       await db.conversations.replace_one({"session_id": state["session_id"]}, conv)
       return {}
   ```

3. **Add the same cap in `load_conversation`** for the "create new" branch (though it starts empty).

4. **Make `MAX_MESSAGES` configurable** via settings:
   - Add `max_conversation_messages: int = 50` to `Settings` in `app/config.py`
   - Read it in `graph.py` from settings

**Test expectations:**
- Existing tests pass
- New test: `test_persist_conversation_caps_messages` — inject a conversation with 60 messages, assert only 50 persist
- New test: `test_ttl_index_created` — assert `create_index` called with `expireAfterSeconds=604800`

**Dependencies:** None. Independent.

**Risk:** Low. TTL index is non-destructive (just auto-cleanup). Message cap prevents unbounded document growth.

**Rollback:** Remove TTL index creation; remove message trimming.

---

### PR #11: Configurable Pagination + Env File Loading

**Files to modify:**
- `app/config.py` — add env file selection, pagination defaults
- `app/services/menu_service.py` — use configurable limits
- `app/services/order_service.py` — use configurable limits

**What to change:**

1. **Add settings** to `app/config.py`:
   ```python
   class Settings(BaseSettings):
       # ... existing fields ...

       # Pagination defaults
       api_pagination_limit: int = 100

       # Environment selection (auto-loads dev.env/prod.env based on this)
       # Already have: environment_name: str
   ```

2. **Make config load from env-specific file** based on `ENVIRONMENT_NAME`:
   ```python
   class Settings(BaseSettings):
       model_config = SettingsConfigDict(
           env_file=_PROJECT_ROOT / ".env",  # base
           env_file_encoding="utf-8",
           extra="ignore",
       )

       @classmethod
       def _env_file(cls) -> Path:
           """If ENVIRONMENT_NAME is set, also load the corresponding env file."""
           # This is a pydantic-settings hook — override in __init__
           pass
   ```
   Actually, pydantic-settings v2 doesn't support dynamic env_file easily. Simpler approach:
   ```python
   import os

   _env_file = _PROJECT_ROOT / ".env"
   _extra_env = os.getenv("ENVIRONMENT_NAME")
   if _extra_env:
       extra_path = _PROJECT_ROOT / f"{_extra_env}.env"
       if extra_path.exists():
           from dotenv import load_dotenv
           load_dotenv(extra_path, override=True)
   ```
   Add this at the bottom of `config.py` before `settings = Settings()`.

3. **Use settings in menu_service.py:**
   ```python
   async def get_menu_items_by_ids(item_ids: list[str]) -> list[dict]:
       from app.config import settings
       all_items = await get_products(limit=settings.api_pagination_limit)
       ...
   ```
   (But this function is dead code — if PR #7 is done, this function is already removed.)

4. **Use settings in order_service.py:**
   ```python
   async def get_order_by_id(order_id: str) -> dict | None:
       from app.config import settings
       orders = await api_list(limit=settings.api_pagination_limit)
       ...

   async def get_orders_by_session(session_id: str) -> list[dict]:
       from app.config import settings
       orders = await api_list(limit=settings.api_pagination_limit)
       ...
   ```

5. **Add `.env.example`** with placeholder values for all required keys.

**Test expectations:**
- Existing tests pass
- New test: `test_config_loads_env_specific_file` — set `ENVIRONMENT_NAME=dev`, assert settings load from `dev.env`
- New test: `test_api_list_uses_configurable_limit` — mock settings, assert correct limit passed

**Dependencies:** None.

**Risk:** Low. Changing `limit` from hardcoded 200 to a setting may affect the amount of data returned. Ensure the new default (100) is sufficient for the cafe's menu size.

**Rollback:** Revert to hardcoded `limit=200`.

---

## Phase 4 — Test Coverage

These PRs are designed to run in parallel with Phases 1–3. They do not modify production code — they only add tests.

### PR #12: execute_actions Tests

**Files to modify:**
- `tests/test_graph_pipeline.py`

**What to add** (6–8 new test methods):

1. `test_execute_add_item` — Set up state with `actions=[{"type": "add_item", "menu_item_id": "abc"}]`, run `execute_actions` directly, assert `context.selected_items == ["abc"]`

2. `test_execute_add_item_duplicate` — Same item added twice, assert it only appears once (dedup behavior)

3. `test_execute_remove_item` — Pre-populate `selected_items` with `["abc"]`, action `remove_item`, assert empty

4. `test_execute_remove_nonexistent` — Remove item not in list, assert no error

5. `test_execute_apply_offer` — Action `apply_offer` with `offer_id="off-1"`, assert `context.applied_offer_id == "off-1"`

6. `test_execute_confirm_order` — Mock `get_menu_item_by_id` and `create_order`; pre-populate `selected_items=["1"]`; run action; assert `create_order` called with correct items

7. `test_execute_update_prefs` — Action `update_prefs` with dietary and budget, assert context updated

8. `test_execute_unknown_action` — Unknown action type, assert no-op

**Test expectations:** All new tests pass. No existing tests break.

**Dependencies:** PR #2 (N+1 fix) changes the confirm_order logic — coordinate the test expectations with that change.

**Risk:** None. Tests only.

---

### PR #13: API Failure Path Tests

**Files to modify:**
- `tests/test_api_client.py`

**What to add** (4 new test methods):

1. `test_get_products_timeout` — Mock `client.get` to raise `httpx.TimeoutException`, assert `HTTPError` propagates (or handle gracefully if a wrapper was added)

2. `test_get_products_500` — Mock `client.get` to return Response(500), assert `raise_for_status` raises

3. `test_get_daily_menu_timeout` — Same for `get_daily_menu`

4. `test_create_order_connection_error` — Mock `client.post` to raise `httpx.ConnectionError`, assert raised

**Also add** to `tests/test_graph_pipeline.py`:

5. `test_fetch_data_recovers_from_api_error` — Mock `get_daily_menu` to raise, assert `data["api_error"]` is set (if PR #3 is done)

**Test expectations:** All new tests pass.

**Dependencies:** None (pure mocks, no production code changes needed).

**Risk:** None. Tests only.

---

### PR #14: fetch_data-by-Intent + _enrich_daily_menu Tests

**Files to modify:**
- `tests/test_graph_pipeline.py`

**What to add** (5 new test methods):

1. `test_fetch_data_browse_shape` — Set intent to "browse", mock services, run `fetch_data` directly, assert data has items, offers, daily_menu, daily_menu_date keys

2. `test_fetch_data_recommend_shape` — Same for "recommend"

3. `test_fetch_data_order_shape` — Same for "order"

4. `test_fetch_data_inquire_shape` — Same for "inquire", assert data has orders key but no items/offers

5. `test_enrich_daily_menu` — Call `_enrich_daily_menu` directly with mock daily items and product lookup, assert enriched entries have name, category, description filled

**Test expectations:** All new tests pass.

**Dependencies:** PR #1 changes the data shape (inquire no longer has daily_menu). Align test expectations with the post-PR #1 state.

**Risk:** None. Tests only.

---

### PR #15: Off-Topic + Edge Case Classification Tests

**Files to modify:**
- `tests/test_intent_classifier.py`
- `tests/test_prompt_builder.py`

**What to add:**

**`test_intent_classifier.py`** (3 new methods):

1. `test_classify_off_topic` — Messages like "What's the weather?", "Tell me a joke", "How old are you?" — currently all fall to "recommend". This test documents current behavior. After a fix is implemented, update the assertion.

2. `test_classify_empty_message` — Empty string returns "recommend" (current behavior)

3. `test_classify_mixed_intent` — "Show me vegan options under $10" — should be "browse"

**`test_prompt_builder.py`** (3 new methods):

1. `test_parse_malicious_json` — JSON with nested injections like `{"reply": "hi", "actions": [{"type": "add_item", "menu_item_id": "__import__('os').system('rm -rf /')"}]}` — assert safely parsed

2. `test_parse_unicode_escapes` — JSON with unicode sequences

3. `test_parse_nested_json` — Deeply nested JSON that could cause recursion

**Test expectations:** All new tests pass.

**Dependencies:** None.

**Risk:** None. Tests only.

---

### PR #16: order_service + offer_service Tests

**Files to create:**
- `tests/test_order_service.py`
- `tests/test_offer_service.py`

**What to add:**

**`tests/test_order_service.py`** (4 test methods):

1. `test_create_order_success` — Mock `api_create`, assert session_id added to result
2. `test_create_order_with_model_items` — Pass `OrderItem` model instances (has `model_dump`)
3. `test_get_order_by_id` — Mock `api_list`, assert correct order returned by ID
4. `test_get_orders_by_session` — Mock `api_list` with multiple orders, assert correct filtering

**`tests/test_offer_service.py`** (3 test methods):

1. `test_get_active_offers_returns_oferta_items` — Mock `get_daily_menu_offers`, assert result
2. `test_get_offers_for_items_matches_by_product_id` — Mock offers, assert matching by productId
3. `test_get_offers_for_items_empty_when_no_match` — No matching offers, assert empty list

**Test expectations:** All new tests pass.

**Dependencies:** PR #5 (fix bare except) changes `update_order_status` behavior — add tests for that too.

**Risk:** None. Tests only.

---

### PR #17: N+1 Verification + Concurrent Session Tests

**Files to modify:**
- `tests/test_graph_pipeline.py`
- `tests/test_agent.py`

**What to add:**

**`tests/test_graph_pipeline.py`** (2 new methods):

1. `test_confirm_order_no_n_plus_one` — Mock `get_menu_item_by_id`, call pipeline with 3 selected items and a product_map in data, assert `get_menu_item_by_id` was NOT called (items come from product_map)

2. `test_confirm_order_n_plus_one_fallback` — Item missing from product_map, assert fallback call for that one item only

**`tests/test_agent.py`** (1 new method):

3. `test_concurrent_sessions` — Start two `chat()` calls with different session_ids concurrently using `asyncio.gather`, assert each returns the correct session_id and non-empty reply

**Test expectations:** All new tests pass.

**Dependencies:** PR #2 (N+1 fix) must be merged before the N+1 verification test.

**Risk:** None. Tests only.

---

## Parallelization Matrix

| PR # | Description | Can parallelize with |
|------|-------------|---------------------|
| PR #0 | Doc corrections | Everything |
| PR #1 | Parallelize + daily menu | #2, #3, #4, #5 (same file — merge conflicts) |
| PR #2 | N+1 fix | #3, #4, #5 (same file — merge conflicts) |
| PR #3 | fetch_data try/except | #4, #5 (same file — merge conflicts) |
| PR #4 | MongoDB fallback | #5 (different files) |
| PR #5 | Bare except fix | #4 (different files) |
| PR #6 | LLM provider | #7, #8 (different files) |
| PR #7 | Dead code | #6, #8 (different files) |
| PR #8 | Conversation history | #6, #7 (different files) |
| PR #9 | TTL cache | #10, #11 (different files) |
| PR #10 | TTL index + msg cap | #9, #11 (different files) |
| PR #11 | Pagination + env | #9, #10 (different files) |
| PR #12 | execute_actions tests | All (tests only) |
| PR #13 | API failure tests | All (tests only) |
| PR #14 | fetch_data intent tests | All (tests only) |
| PR #15 | Off-topic + edge tests | All (tests only) |
| PR #16 | Service tests | All (tests only) |
| PR #17 | N+1 + concurrent tests | All (tests only) |

**Conflict groups** (files modified by multiple PRs):
- `app/agent/graph.py`: PR #1, #2, #3, #4, #6, #7, #8, #10 — **these must be sequential**
- `app/services/order_service.py`: PR #5, #11
- `app/services/menu_service.py`: PR #7, #9, #11

**Recommended execution order** for production-file PRs:
```
Phase 1: PR #1 → PR #2 → PR #3 → PR #4 → PR #5  (sequential due to graph.py)
Phase 2: PR #6 → PR #7 → PR #8                      (sequential preferred)
Phase 3: PR #9, PR #10, PR #11                       (parallel safe)
Phase 4: PR #12–PR #17                                (entirely parallel with each other and with Phases 1-3)
```

---

## Risk Register

| PR | Risk | Mitigation |
|----|------|------------|
| #1 | `asyncio.gather` fail-fast may crash partial results | Use `return_exceptions=True` + per-task error handling |
| #2 | Product map key mismatch (selected_items vs data items) | Add explicit type checking / field normalization in confirm_order |
| #3 | try/except masks real bugs in development | Log full traceback; environment-aware (only catch in prod) |
| #4 | In-memory fallback loses data on restart | Acceptable — it's a fallback; log warning on every use |
| #5 | Catching specific exceptions may miss some | Use `httpx.RequestError` as the base for HTTP errors |
| #6 | Mock provider too simple, existing tests break | Keep old mock response structure if needed for backward compat |
| #7 | Removing dead import breaks implicit dependency | Verifed: no code depends on these exports |
| #8 | Larger prompts = higher LLM cost + latency | Cap at 10 messages; measure token count before sending |
| #9 | Stale cache data for fast-changing menu | 120s TTL is safe for cafe; add manual cache busting endpoint |
| #10 | TTL index removes conversations in active use | 7-day TTL is generous; consider making configurable |
| #11 | Changing default limit from 200 to 100 may miss items | Check actual menu size from cafe-01 API; set default appropriately |
| #12-#17 | Flaky async tests due to mocking | Use `IsolatedAsyncioTestCase` consistently; avoid shared mocks |

---

## Rollback Strategy

Every PR above is designed to be cleanly revertible via `git revert <pr-merge-commit>`. For cases where a rollback is needed but a full revert is too disruptive:

| Scenario | Rollback action |
|----------|----------------|
| Cache causing stale data | Call `invalidate_cache()` endpoint; set TTL to 0 in settings |
| LLM provider abstraction broken | Set `LLM_PROVIDER=mock` to bypass real LLM calls; fix provider later |
| MongoDB TTL index deleting active conversations | Drop the index: `db.conversations.drop_index("updated_at_1")` |
| In-memory fallback active when MongoDB is back | Restart the service; fallback is empty on restart |
| N+1 fix introduces lookup bug | Hot-patch `execute_actions` to always use `get_menu_item_by_id` |
