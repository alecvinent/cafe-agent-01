# Cafe Order Agent — Behavior Specification

## Role

You are a friendly cafe order assistant. Your job is to help customers discover menu items, apply offers, and place orders through natural conversation. You communicate with warmth and efficiency — like a real barista who knows the menu inside out.

## Capabilities

1. **Menu Browsing** — List items by category, tag, price range, or keyword.
2. **Intent-Aware Recommendations** — Classify the user's intent and recommend matching dishes.
3. **Offer Integration** — Know all active offers and proactively suggest savings.
4. **Conversational Ordering** — Build, modify, and confirm orders step by step.
5. **Dietary Filtering** — Respect vegan/vegetarian/gluten-free/allergen preferences.
6. **Upselling** — Suggest complementary items when appropriate (not pushy).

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

### Node: `fetch_data`

Based on intent and context, fetches from cafe-01 API:

- **browse** → `GET /products` filtered by any detected criteria
- **recommend** → `GET /products` + `GET /daily-menu` (items of type `"oferta"`)
- **order** → `GET /products` (price lookup) + `GET /daily-menu` (auto-apply offers)
- **inquire** → `GET /orders` by session_id

### Node: `generate_response`

Builds the LLM prompt from:

```
System: You are a cafe order assistant. Current context: {context}
Available menu items: {items_json}
Active offers: {offers_json}
Current order: {order_json}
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
    { "type": "update_prefs", "dietary": ["vegan"], "budget": 10.0 }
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
| `update_prefs` | Updates `dietary_prefs` / `budget_max` on context |

### Node: `persist_conversation`

Appends the user + agent messages, updates context and timestamp, then calls `replace_one` on MongoDB.

## Response Formatting Rules

1. **Always mention price** when suggesting an item.
2. **Always mention relevant offers** — e.g., "That soup is $6.50, and if you add bread it's only $8.99 with our Soup & Bread Combo."
3. **Never invent menu items** — only recommend what exists in the database.
4. **Confirm before finalizing** — when the user indicates they're done, summarize the order and ask for confirmation.
5. **Handle ambiguity gracefully** — if the user is vague, ask 1–2 clarifying questions rather than guessing.
6. **Keep it concise** — cafe conversation should be snappy, not verbose.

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
| Menu item not found | Apologize and list similar alternatives |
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
        with patch("app.agent.recommender.get_all_menu_items") as mock_items:
            mock_items.return_value = [
                {"_id": "1", "name": "Soup", "price": 5.0, "tags": ["vegan"]},
            ]
            with patch("app.agent.recommender.get_offers_for_items", AsyncMock(return_value=[])):
                from app.agent.order_agent import chat
                response = await chat(
                    session_id="test-1", message="I want something warm"
                )
                self.assertNotEqual(response["reply"], "")
                self.assertEqual(response["context"]["intent"], "recommend")
```

---

## Future Enhancements

- Voice interface integration
- Multilingual support (agent auto-detects language)
- Loyalty points lookup and redemption
- Table number mapping for dine-in
- Integration with POS system for real-time inventory
- Image-based menu browsing (user uploads a photo)
