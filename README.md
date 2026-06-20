# Cafe Agent — AI-Powered Cafe Order Assistant

An intelligent order-taking agent that understands natural language requests, fetches menu items and offers from the **cafe-01 API**, and recommends dishes to customers. Built with LangGraph + FastAPI. Conversation history is persisted in MongoDB.

## Architecture

```
┌──────────────┐      ┌──────────────┐      ┌──────────────────┐
│   Client     │─────▶│   FastAPI    │─────▶│  LangGraph       │
│ (REST/CLI)   │      │  (app/main)  │      │  StateGraph      │
│              │      │              │      │  6 nodes         │
│  POST /agent │      │  chat()      │      │  ainvoke()       │
│  /chat       │      │  order_agent │      └──────┬───────────┘
│  /menu/*     │      │  .py         │             │
│  /orders/*   │      └──────────────┘             │
└──────────────┘                                   │
                                                   ▼
                                       ┌─────────────────────┐
                                       │   cafe-01 API       │
                                       │  httpx client       │
                                       │  /products          │
                                       │  /daily-menu        │
                                       │  /orders            │
                                       └──────────┬──────────┘
                                                  │
                                       ┌──────────▼──────────┐
                                       │   MongoDB (Motor)    │
                                       │  conversations       │
                                       └─────────────────────┘
```

## Tech Stack

| Layer | Technology |
|-------|------------|
| **Web framework** | FastAPI (async) |
| **Agent orchestration** | LangGraph `StateGraph` |
| **LLM providers** | OpenAI, Anthropic, OpenRouter (or `mock` for dev) |
| **Database** | MongoDB via `motor` (async) — conversations only |
| **Menu source** | cafe-01 API (HTTP via `httpx`) |
| **Validation** | Pydantic v2 + pydantic-settings |
| **Auth** | Optional `X-API-Key` header |
| **Rate limiting** | slowapi |
| **Dev tools** | pre-commit, ruff |
| **Testing** | `unittest` (stdlib) with `IsolatedAsyncioTestCase` |

## Prerequisites

- Python 3.11+
- [Poetry](https://python-poetry.org/)
- MongoDB (local via Docker, or remote)
- cafe-01 API running (the upstream menu/order service)
- (Optional) API key for OpenAI / Anthropic / OpenRouter

## Quick Start

```bash
# 1. Install dependencies
poetry install

# 2. Copy environment template and edit as needed
cp .env.example .env
# Set MONGO_URL, DB_NAME, CAFE_API_BASE_URL at minimum

# 3. Start MongoDB (Docker)
docker run -d -p 27017:27017 --name cafe-mongo mongo:7

# 4. Seed MongoDB indexes
poetry run python -m app.database.seed

# 5. Ensure cafe-01 API is running at CAFE_API_BASE_URL

# 6. Run the server
poetry run uvicorn app.main:app --reload
```

With `LLM_PROVIDER=mock` (default) the agent works without any API key — it uses a built-in template-based responder.

## Configuration

Core environment variables (see `.env.example` for all options):

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `MONGO_URL` | yes | — | MongoDB connection string |
| `DB_NAME` | yes | — | Database name |
| `CAFE_API_BASE_URL` | yes | — | cafe-01 API base URL |
| `LLM_PROVIDER` | no | `mock` | `mock`, `openai`, `anthropic`, or `openrouter` |
| `LLM_API_KEY` | no | — | API key for `openai`/`anthropic` |
| `OPENROUTER_API_KEY` | no | — | API key for `openrouter` |
| `API_KEY` | no | — | If set, all endpoints require `X-API-Key` header |
| `WHATSAPP_CONTACT` | no | — | Fallback contact when daily menu is empty |

## API Endpoints

All endpoints (except `/health`) require `X-API-Key` header if `API_KEY` is set.

### Agent

| Method | Path | Rate Limit | Description |
|--------|------|------------|-------------|
| `POST` | `/agent/chat` | 10/min | Send a message to the agent |
| `POST` | `/agent/reset?session_id=` | — | Delete conversation history for a session |

### Menu

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/menu` | List full product catalog (filters: `category`, `tag`, `max_price`, `search`) |
| `GET` | `/menu/categories` | List all product categories |
| `GET` | `/menu/{id}` | Get a single menu item |

### Orders

| Method | Path | Rate Limit | Description |
|--------|------|------------|-------------|
| `POST` | `/orders` | 20/min | Place an order |
| `GET` | `/orders` | — | List orders by `?session_id=` |
| `GET` | `/orders/{id}` | — | Get order by ID |
| `PATCH` | `/orders/{id}/status` | — | Update order status |

### Health

| Method | Path | Rate Limit |
|--------|------|------------|
| `GET` | `/health` | 10/min |

## Agent Pipeline (LangGraph)

The agent workflow is a 6-node `StateGraph`:

```
User Message
    │
    ▼
┌──────────────────────────────────┐
│  load_conversation               │  Load or create MongoDB document
├──────────────────────────────────┤
│  classify_intent                 │  Regex-based intent + dietary/budget extraction
├──────────────────────────────────┤
│  fetch_data                      │  HTTP calls to cafe-01 API
│                                  │  (products, daily-menu, orders)
├──────────────────────────────────┤
│  generate_response               │  Build prompt → call LLM → parse JSON
├──────────────────────────────────┤
│  execute_actions                 │  add_item, remove_item, apply_offer,
│                                  │  confirm_order, update_prefs
├──────────────────────────────────┤
│  persist_conversation            │  Save to MongoDB
└──────┬───────────────────────────┘
       ▼
  Reply + Actions
```

**Key constraint:** The agent only recommends items from today's daily menu. The full product catalog is used internally for enrichment (name, price, tags, description lookup) but is never shown directly to the user.

## Testing

```bash
# All tests (unit only)
poetry run python -m unittest discover -s tests -v

# Single test file
poetry run python -m unittest tests.test_intent_classifier -v

# With integration tests (requires cafe-01 API + MongoDB)
TEST_INTEGRATION=1 poetry run python -m unittest discover -s tests -v

# Lint
poetry run ruff check app/ tests/

# Format check
poetry run ruff format --check app/ tests/
```

Tests use `unittest.IsolatedAsyncioTestCase` for async tests. No pytest dependency.

## Streamlit Demo

A chat-based demo UI is included for interactive testing:

```bash
poetry run streamlit run streamlit_app.py
```

Opens a browser UI with:
- Natural language chat input
- Session management (auto-generated session IDs)
- Quick-action buttons for common queries
- Debug panel showing agent context (intent, selected items, preferences)

## Agent Behavior

The agent follows these rules:

1. **Always mentions price** when suggesting an item
2. **Always mentions relevant offers** (e.g. "add bread for $2 extra with Soup & Bread Combo")
3. **Never invents menu items** — only recommends what exists in the database
4. **Suggests variations** using product details (e.g. gluten-free options, add-ons)
5. **Confirms before finalizing** — summarizes the order and asks for confirmation
6. **Handles ambiguity gracefully** — asks 1–2 clarifying questions rather than guessing
7. **WhatsApp fallback** — if daily menu is empty, provides the configured WhatsApp contact
