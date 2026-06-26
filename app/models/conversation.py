from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict, Field


class Message(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "role": "agent",
                "content": "Great choice! A cappuccino is $4.50.",
                "timestamp": "2026-06-17T12:00:00Z",
            }
        },
    )
    role: str  # "user" | "agent"
    content: str = Field(max_length=2000)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))


class Context(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "intent": "order",
                "dietary_prefs": ["vegan"],
                "tag_prefs": ["spicy"],
                "budget_max": 10.0,
                "selected_items": ["665a1b2c3d4e5f6a7b8c9d0e"],
                "current_order_items": [],
                "applied_offer_id": None,
            }
        },
    )
    intent: str = "browse"  # browse | recommend | order | inquire | off_topic
    dietary_prefs: list[str] = []
    tag_prefs: list[str] = []
    budget_max: float | None = None
    selected_items: list[str] = []
    current_order_items: list[dict] = []
    applied_offer_id: str | None = None


class Conversation(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "session_id": "abc123",
                "messages": [
                    {
                        "role": "user",
                        "content": "What's good today?",
                        "timestamp": "2026-06-17T12:00:00Z",
                    },
                    {
                        "role": "agent",
                        "content": "We've got Spicy Lentil Soup ($6.50) and more!",
                        "timestamp": "2026-06-17T12:00:05Z",
                    },
                ],
                "context": {
                    "intent": "recommend",
                    "dietary_prefs": [],
                    "budget_max": None,
                    "selected_items": [],
                    "current_order_items": [],
                    "applied_offer_id": None,
                },
                "created_at": "2026-06-17T12:00:00Z",
                "updated_at": "2026-06-17T12:00:05Z",
            }
        },
    )
    session_id: str
    messages: list[Message] = []
    context: Context = Field(default_factory=Context)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ChatRequest(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "session_id": "abc123",
                "message": "I'll take a cappuccino",
            }
        },
    )
    session_id: str = Field(pattern=r"^[a-zA-Z0-9_-]+$")
    message: str = Field(max_length=2000)


class ChatResponse(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "session_id": "abc123",
                "reply": "Great choice! A cappuccino is $4.50. Want to add a pastry for $2 extra?",
                "actions": [
                    {"type": "add_item", "menu_item_id": "665a1b2c3d4e5f6a7b8c9d0e", "quantity": 1}
                ],
                "context": {
                    "intent": "order",
                    "dietary_prefs": [],
                    "budget_max": None,
                    "selected_items": ["665a1b2c3d4e5f6a7b8c9d0e"],
                    "current_order_items": [],
                    "applied_offer_id": None,
                },
            }
        },
    )
    session_id: str
    reply: str
    actions: list[dict] = []
    context: Context
