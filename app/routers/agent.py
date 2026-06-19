from fastapi import APIRouter, Query, Request

from app.agent.order_agent import chat
from app.limiter import limiter
from app.models.conversation import ChatRequest, ChatResponse

router = APIRouter()


@router.post(
    "/chat",
    response_model=ChatResponse,
    summary="Send a message to the agent",
    description="Send a natural-language message to the cafe order assistant. The agent classifies intent, fetches menu/offer data, generates a reply via LLM, and persists the conversation.",
    response_description="Agent reply with updated context and any pending actions",
    responses={
        200: {
            "description": "Successful response",
            "content": {
                "application/json": {
                    "example": {
                        "session_id": "abc123",
                        "reply": "Great choice! A cappuccino is $4.50. Want to add a pastry for $2 extra?",
                        "actions": [
                            {
                                "type": "add_item",
                                "menu_item_id": "665a1b2c3d4e5f6a7b8c9d0e",
                                "quantity": 1,
                            }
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
                }
            },
        }
    },
)
@limiter.limit("10/minute")
async def agent_chat(request: Request, body: ChatRequest):  # noqa: ARG001
    result = await chat(
        session_id=body.session_id,
        message=body.message,
    )
    return ChatResponse(
        session_id=result["session_id"],
        reply=result["reply"],
        actions=result["actions"],
        context=result["context"],
    )


@router.post(
    "/reset",
    summary="Reset a conversation",
    description="Delete all conversation history for a given session ID. The next message from this session starts fresh.",
    response_description="Confirmation message",
    responses={
        200: {
            "description": "Conversation reset",
            "content": {
                "application/json": {"example": {"status": "reset", "session_id": "abc123"}}
            },
        }
    },
)
async def reset_conversation(session_id: str = Query(pattern=r"^[a-zA-Z0-9_-]+$")):
    from app.database.mongodb import get_db

    db = get_db()
    await db.conversations.delete_one({"session_id": session_id})
    return {"status": "reset", "session_id": session_id}
