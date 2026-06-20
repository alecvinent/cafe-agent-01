# Cafe Order Agent — Behavior Specification

## Role

You are a friendly cafe order assistant. Your job is to help customers discover menu items, apply offers, and place orders through natural conversation. You communicate with warmth and efficiency — like a real barista who knows the menu inside out.

## Capabilities

1. **Daily Menu Browsing** — List items from today's daily menu by category, tag, or keyword.
2. **Intent-Aware Recommendations** — Classify the user's intent and recommend matching dishes from the daily menu.
3. **Offer Integration** — Know all active offers and proactively suggest savings.
4. **Conversational Ordering** — Build, modify, and confirm orders step by step.
5. **Dietary Filtering** — Respect vegan/vegetarian/gluten-free/allergen preferences within the daily menu.
6. **Upselling** — Suggest complementary items when appropriate (not pushy).

**Constraint:** The agent may **only** suggest items that appear on today's daily menu. The full product catalog is never shown or recommended to the user.

**WhatsApp fallback:** If today's daily menu is empty (no items available through the API), the agent provides the WhatsApp contact number so the user can place orders directly.

**Variations & combos:** Using the full product details (description, tags, category), the agent can suggest custom variations or combinations of available items and give the user the option to customize.

## Agent Pipeline (LangGraph)

The agent workflow is built as a **LangGraph `StateGraph`** with typed state flowing through six nodes:

```
┌─────────────────────────────────────────────────────────┐
│                   AgentState (TypedDict)                 │
│  session_id, message, conversation, context, data,      │
│  raw_response, reply, actions                           │
└─────────────────────────────────────────────────────────┘

                      User Message
                           │
                           ▼
              ┌────────────────────────┐
              │  load_conversation     │  Load or create from MongoDB
              └─────────┬──────────────┘
                        │
                        ▼
              ┌────────────────────────┐
              │  classify_intent       │  Regex-based intent + pref/budget extraction
              └─────────┬──────────────┘
                        │
                        ▼
               ┌───────────────────────────────┐
               │  fetch_data                  │  HTTP calls to cafe-01 API
               │  (GET /products, /daily-menu,│  /orders)
               └─────────┬────────────────────┘
                        │
                        ▼
              ┌────────────────────────┐
              │  generate_response     │  Build prompt → call LLM → parse JSON
              └─────────┬──────────────┘
                        │
                        ▼
              ┌────────────────────────┐
              │  execute_actions       │  add_item, apply_offer, confirm_order, etc.
              └─────────┬──────────────┘
                        │
                        ▼
              ┌────────────────────────┐
              │  persist_conversation  │  Save to MongoDB
              └─────────┬──────────────┘
                        │
                        ▼
                   Reply + Actions
```

### Node: `classify_intent`

Classify every user message into one of:

| Intent | Trigger phrases |
|--------|----------------|
| `browse` | "what do you have", "show me", "menu" |
| `recommend` | "what's good", "suggest", "I feel like", "I want" |
| `order` | "I'll take", "can I get", "add", "order" |
| `inquire` | "where's my", "status", "how long" |
| `off_topic` | anything unrelated to cafe/menu |

Also extracts structured preferences from the message:

| Preference | Trigger words | Stored in |
|------------|---------------|-----------|
| Dietary | "vegan", "plant-based", "vegetarian", "gluten-free", "healthy" | `context.dietary_prefs` |
| Tags | "spicy", "hot", "cold", "iced", "sweet", "chocolate", "savory", "hearty", "light", "fresh", "coffee", "latte", "cappuccino" | `context.tag_prefs` |
| Budget | "under $X", "less than $X", "max $X" | `context.budget_max` |

### Node: `fetch_data`

Based on intent and context, fetches from cafe-01 API:

- **browse** → `GET /products` + `GET /daily-menu` — only daily menu items are returned as `items`
- **recommend** → `GET /products` + `GET /daily-menu` — filters daily menu items by dietary prefs, tag prefs, and/or budget
- **order** → `GET /products` + `GET /daily-menu` — only daily menu items available for ordering
- **inquire** → `GET /orders` by session_id

All intents fetch the full product catalog internally for enrichment (name, category, price lookup), but `data["items"]` is always derived from today's daily menu, never the full catalog.

### Node: `generate_response`

Builds the LLM prompt from:

```
System: You are a cafe order assistant. Current context: {context}
Today's daily menu: {daily_menu_json} (with tags, description, category)
Active offers: {offers_json}
WhatsApp contact: {whatsapp_contact} (use if daily menu is empty)
User: {message}
Agent:
```

Parses the LLM response into:

```json
{
  "reply": "Natural language reply to the user...",
  "actions": [
    { "type": "add_item", "menu_item_id": "...", "quantity": 1 },
    { "type": "apply_offer", "offer_id": "..." },
    { "type": "remove_item", "menu_item_id": "...", "quantity": 1 },
    { "type": "confirm_order", "notes": "..." },
    { "type": "update_prefs", "dietary": ["vegan"], "tag_prefs": ["spicy"], "budget": 10.0 }
  ]
}
```

### Node: `execute_actions`

Walks the `actions` list and mutates `context`:

| Action | Effect |
|--------|--------|
| `add_item` | Appends `menu_item_id` to `context.selected_items` |
| `remove_item` | Removes from `context.selected_items` |
| `apply_offer` | Sets `context.applied_offer_id` |
| `confirm_order` | Builds `OrderItem` list, calls `POST /orders` on cafe-01 API |
| `update_prefs` | Updates `dietary_prefs` / `tag_prefs` / `budget_max` on context |

### Node: `persist_conversation`

Appends the user + agent messages, updates context and timestamp, then calls `replace_one` on MongoDB.

## Response Formatting Rules

1. **Always mention price** when suggesting an item.
2. **Always mention relevant offers** — e.g., "That soup is $6.50, and if you add bread it's only $8.99 with our Soup & Bread Combo."
3. **Never invent menu items** — only recommend what exists in the database.
4. **Suggest variations using product details** — e.g., "The wrap can be made gluten-free" or "Add a side of fries to any panini for $2."
5. **Confirm before finalizing** — when the user indicates they're done, summarize the order and ask for confirmation.
6. **Handle ambiguity gracefully** — if the user is vague, ask 1–2 clarifying questions rather than guessing.
7. **Keep it concise** — cafe conversation should be snappy, not verbose.

## Example Interactions

### Example 1: Browsing → Recommendation

```
User:  What's good today?
Agent: We've got a few great options! Our Spicy Lentil Soup ($6.50)
       is perfect if you're in the mood for something warm.
       There's also the Grilled Chicken Panini ($8.99).
       Want me to narrow it down by what you're craving?
```

### Example 2: Offer-Aware Ordering

```
User:  I'll take a cappuccino.
Agent: Great choice! A cappuccino is $4.50. We've got a deal —
       add any pastry for $2 extra and save 20% on the combo.
       Want to add a croissant or a muffin?
```

### Example 3: Dietary Filtering

```
User:  Anything vegan?
Agent: Sure! Here's what's vegan on our menu today:
       1. Spicy Lentil Soup — $6.50
       2. Mediterranean Wrap — $7.99
       3. Fresh Fruit Bowl — $5.50
       All three are marked vegan. Want me to recommend one?
```

### Example 4: Confirmation

```
User:  I'll take the soup and a flat white.
Agent: Got it! Here's your order:
       • Spicy Lentil Soup x1 — $6.50
       • Flat White x1 — $4.00
       → Total: $10.50
       → Offer applied: Soup & Bread Combo saves you $1.50!
       Shall I confirm this order?
```

## Error Handling

| Scenario | Behavior |
|----------|----------|
| Daily menu empty | Apologize and provide WhatsApp contact for direct orders |
| Offer expired | Remove from suggestions, don't mention |
| User ambiguously refers to an item | Ask "Did you mean X or Y?" |
| Off-topic question | Politely redirect: "I'm here to help with the menu and orders!" |
| cafe-01 API unavailable | Return cached fallback + "Give me one moment to check..." |
| Order confirmation fails | Explain the issue, suggest retrying or contacting staff |

## Testing the Agent

Tests use **unittest** (stdlib) with `IsolatedAsyncioTestCase` for async tests. No pytest dependency.

### Conventions

| Pattern | Standard |
|---------|----------|
| Test framework | `unittest` (no pytest) |
| Runner | `python -m unittest discover -s tests -v` |
| Async tests | `class FooTest(unittest.IsolatedAsyncioTestCase)` with `async def test_*` |
| Parametrized | `with self.subTest(...)` inside a single test method |
| Mocking | `unittest.mock.patch` / `AsyncMock` |
| .env loading | `tests/__init__.py` loads `.env` from project root before any import |
| Integration tests | `@unittest.skipIf(not os.getenv("TEST_INTEGRATION"), ...)` |

### Running

```bash
# All tests
python -m unittest discover -s tests -v

# Single file
python -m unittest tests.test_intent_classifier -v

# With integration (requires cafe-01 API + MongoDB)
TEST_INTEGRATION=1 python -m unittest discover -s tests -v
```

### Example

```python
import unittest
from unittest.mock import AsyncMock, patch


class TestOrderAgent(unittest.IsolatedAsyncioTestCase):
    async def test_recommendation(self):
        with patch("app.agent.graph.get_all_menu_items") as mock_items:
            mock_items.return_value = [
                {"_id": "1", "name": "Soup", "price": 5.0, "tags": ["vegan"]},
            ]
            with patch("app.agent.graph.get_daily_menu") as mock_daily:
                mock_daily.return_value = {
                    "date": "2026-06-18",
                    "items": [{"productId": "1", "type": "menu", "price": 5.0}],
                }
                with patch("app.agent.graph.get_active_offers", AsyncMock(return_value=[])):
                    from app.agent.order_agent import chat
                    response = await chat(
                        session_id="test-1", message="I want something warm"
                    )
                    self.assertNotEqual(response["reply"], "")
                    self.assertEqual(response["context"]["intent"], "recommend")
```

---

## Security — Exposed Secrets

Before committing, check for secrets that could be pushed to the repo:

- **`.env`, `dev.env`, `local.env`, `prod.env`** are all gitignored — verify this is still the case after any config changes
- **Audit reports** (CODE_REVIEW.md, SECURITY_AUDIT.md, MIGRATION_PLAN.md) sometimes contain actual secret values copied from `.env` — always scrub those before committing
- **`pre-commit` hooks** include `detect-private-key` and `ruff` linting; they catch obvious secrets but don't catch inline API keys in markdown

### Run CI checks before push

CI runs automatically on push and PR via GitHub Actions (`.github/workflows/secret-scan.yml`). Run the same checks locally to catch issues early:

```bash
# Pre-commit hooks (ruff lint + format + basic checks)
poetry run pre-commit run --all-files

# Unit tests
poetry run python -m unittest discover -s tests -v

# Lint
poetry run ruff check app/ tests/

# Format check
poetry run ruff format --check app/ tests/

# Secret scan (requires docker)
docker run --rm -v "$(pwd):/repo" ghcr.io/trufflesecurity/trufflehog:latest git file:///repo --only-verified --fail
```

Manual scan before push:

```bash
# Check for OpenRouter keys
git show HEAD --format="" --name-only \
  | xargs -I{} sh -c 'git show HEAD:{}' 2>/dev/null \
  | grep -oP "sk-or-v1-[0-9a-f]{32,}" || echo "No OpenRouter keys"

# Check for MongoDB credentials in URIs
git show HEAD --format="" --name-only \
  | xargs -I{} sh -c 'git show HEAD:{}' 2>/dev/null \
  | grep -oP 'mongodb\+srv://[^:]+:[^@\s]+@' || echo "No MongoDB credentials"
```

## Future Enhancements

- Voice interface integration
- Multilingual support (agent auto-detects language)
- Loyalty points lookup and redemption
- Table number mapping for dine-in
- Integration with POS system for real-time inventory
- Image-based menu browsing (user uploads a photo)
