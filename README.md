# Cafe Agent — AI-Powered Cafe Order Assistant

An intelligent order-taking agent for cafes that understands natural language requests, fetches menu items and offers from the **cafe-01 API** (`http://localhost:3000/api/v1`), and recommends dishes to customers. Conversation history is persisted in MongoDB.

## Architecture

```
┌──────────────┐     ┌──────────────────┐     ┌─────────────┐
│   Client     │────▶│   FastAPI App    │────▶│  AI Agent   │
│ (Web/Mobile) │     │  (REST + SSE)    │     │  (LLM/NLP)  │
└──────────────┘     └──────────────────┘     └──────┬──────┘
                                                     │
                          ┌──────────────────────────┤
                          ▼                          ▼
                   ┌──────────────┐          ┌──────────────┐
                   │  cafe-01 API │          │   MongoDB    │
                   │  /api/v1     │          │ (conversations│
                   │  ─ products  │          │  only)       │
                   │  ─ orders    │          └──────────────┘
                   │  ─ daily-menu│
                   └──────────────┘
```

### Layers

| Layer | Responsibility |
|-------|---------------|
| **Routers** | HTTP endpoints, request validation |
| **Agent** | LangGraph pipeline (intent, fetch, LLM, actions) |
| **Services** | HTTP client to cafe-01 API (products, orders, daily-menu) |
| **Models** | Pydantic schemas for conversation state |
| **Database** | MongoDB connection — conversations only |

## Tech Stack

- **FastAPI** — async Python web framework
- **MongoDB** (via `motor`) — conversation persistence only
- **cafe-01 API** — source of truth for products, orders, daily menu
- **LangGraph** — workflow orchestration (StateGraph)
- **Pydantic** — data validation & settings
- **LLM** (OpenAI / Anthropic / OpenRouter) — natural language understanding

---

## User Stories

### Customer-facing

1. **Natural Language Search**
   > As a customer, I want to describe my craving in plain English so the agent can find matching dishes.
   - *Acceptance:* "I want something warm and spicy" returns all spicy soups and curries.

2. **Offer-Aware Recommendations**
   > As a customer, I want the agent to tell me about current deals and discounts so I can save money.
   - *Acceptance:* Agent surfaces active offers when recommending items or when user asks "any deals?"

3. **Dietary Preference Filtering**
   > As a customer with dietary restrictions, I want the agent to recommend only items that fit my needs.
   - *Acceptance:* "What's vegan here?" filters out non-vegan items; agent explains why.

4. **Combo & Meal Deal Suggestions**
   > As a customer, I want the agent to suggest combos or meal bundles based on what I'm ordering.
   - *Acceptance:* Adding a sandwich triggers "Would you like a combo with fries and a drink for $2 extra?"

5. **Conversational Ordering**
   > As a customer, I want to place, modify, and confirm my order through natural conversation.
   - *Acceptance:* "I'll take two cappuccinos and a croissant" → agent confirms items, totals, and asks for confirmation.

6. **Order Status Inquiry**
   > As a customer, I want to ask about my order status.
   - *Acceptance:* "Where's my order?" returns current status (preparing/ready/served).

7. **Budget-Conscious Suggestions**
   > As a customer on a budget, I want the agent to recommend items within a price range.
   - *Acceptance:* "Something under $8" returns only items ≤ $8.

### Cafe Owner / Admin

8. **Upselling**
   > As a cafe owner, I want the agent to intelligently upsell based on the customer's current selection.
   - *Acceptance:* Customer orders coffee → agent suggests a pastry with 10% off.

9. **Menu & Offer Management**
   > As a cafe owner, I want to manage menu items and offers via the cafe-01 admin panel and have the agent immediately reflect changes.
   - *Acceptance:* Adding a new product or daily offer in cafe-01 makes it available for agent recommendations within seconds.

---

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/agent/chat` | Send a message to the agent (returns JSON) |
| `GET`  | `/agent/chat/stream` | SSE stream of agent response |
| `POST` | `/agent/reset` | Reset conversation context |
| `GET`  | `/menu` | List all menu items |
| `GET`  | `/menu/{id}` | Get menu item details |
| `GET`  | `/offers` | List daily offers (type `"oferta"`) |
| `POST` | `/orders` | Place an order |
| `GET`  | `/orders/{id}` | Get order status |

---

## Data Sources

| Data | Source | Details |
|------|--------|---------|
| Menu items | cafe-01 API | `GET /api/v1/products` — public, paginated |
| Offers / deals | cafe-01 API | `GET /api/v1/daily-menu` — items of type `"oferta"` |
| Orders | cafe-01 API | `POST /api/v1/orders`, `GET /api/v1/orders` |
| Conversations | MongoDB | Collection: `conversations` (session_id, messages, context) |

### `conversations` (MongoDB only)

```json
{
  "_id": "ObjectId",
  "session_id": "string",
  "messages": [
    { "role": "user | agent", "content": "...", "timestamp": "ISO datetime" }
  ],
  "context": {
    "intent": "browse | recommend | order | inquire",
    "selected_items": [],
    "dietary_prefs": [],
    "budget_max": null
  },
  "created_at": "ISO datetime",
  "updated_at": "ISO datetime"
}
```

---

## Agent Pipeline (LangGraph)

The agent is orchestrated via a **LangGraph `StateGraph`** with typed `AgentState` flowing through six connected nodes:

```
User Input
    │
    ▼
┌──────────────────────────────┐
│  load_conversation           │  ← loads or creates conversation from MongoDB
└──────────────┬───────────────┘
               ▼
┌──────────────────────────────┐
│  classify_intent             │  ← regex-based intent + dietary/budget extraction
└──────────────┬───────────────┘
               ▼
┌──────────────────────────────┐
│  fetch_data                  │  ← HTTP calls to cafe-01 API
│                              │     GET /products, /daily-menu, /orders
└──────────────┬───────────────┘
               ▼
┌──────────────────────────────┐
│  generate_response           │  ← constructs LLM prompt, calls model, parses JSON
└──────────────┬───────────────┘
               ▼
┌──────────────────────────────┐
│  execute_actions             │  ← walks action list, mutates context
│                              │     POST /orders via cafe-01 API
└──────────────┬───────────────┘
               ▼
┌──────────────────────────────┐
│  persist_conversation        │  ← saves conversation to MongoDB
└──────────────┬───────────────┘
               ▼
          Reply + Actions
```

---

## Getting Started

```bash
# Install dependencies
poetry install

# Environment — copy one of the templates
cp local.env .env    # local MongoDB
# or: cp dev.env .env  # shared dev server

# Activate the virtualenv
poetry shell

# Start MongoDB (Docker) — if using local
docker run -d -p 27017:27017 --name cafe-mongo mongo:7

# Seed indexes (creates MongoDB conversation indexes)
poetry run python -m app.database.seed

# Make sure cafe-01 is running (separate project)
# cd ../cafe-01 && npm run dev

# Run the server
poetry run uvicorn app.main:app --reload

# Test the agent
curl -X POST http://localhost:8000/agent/chat \
  -H "Content-Type: application/json" \
  -d '{"session_id": "test-1", "message": "I want something warm and spicy"}'

# Run tests
poetry run pytest
```

---

## Configuration

Environment variables via `local.env` / `dev.env` / `prod.env` (copy one to `.env`):

| Variable | Required | Description |
|----------|----------|-------------|
| `MONGO_URL` | yes | MongoDB connection string (conversations only) |
| `DB_NAME` | yes | Database name (shared with cafe-01) |
| `AI_MODEL` | yes | Model identifier (e.g. `openai/gpt-oss-120b:free`) |
| `LLM_PROVIDER` | yes | LLM backend (`mock`, `openai`, `anthropic`, `openrouter`) |
| `LLM_API_KEY` | no | API key for `openai` / `anthropic` |
| `OPENROUTER_API_KEY` | no | API key for `openrouter` |
| `CAFE_API_BASE_URL` | yes | cafe-01 API base URL (e.g. `http://localhost:3000/api/v1`) |
| `CAFE_API_TEST_SECRET` | no | Test secret to bypass auth in dev |
| `ENVIRONMENT_NAME` | yes | Environment label |

This project shares the `yordanbistro` database with the **cafe-01** project.
