from datetime import UTC, datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field


class OrderStatus(str, Enum):
    pending = "pending"
    confirmed = "confirmed"
    preparing = "preparing"
    ready = "ready"
    served = "served"
    cancelled = "cancelled"


class OrderItem(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "menu_item_id": "665a1b2c3d4e5f6a7b8c9d0e",
                "name": "Spicy Lentil Soup",
                "quantity": 2,
                "unit_price": 6.50,
            }
        },
    )
    menu_item_id: str = Field(pattern=r"^[a-zA-Z0-9_-]+$")
    name: str = Field(max_length=200, min_length=1)
    quantity: int = Field(ge=1, le=100, default=1)
    unit_price: float = Field(ge=0, le=10000)


class Order(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "session_id": "abc123",
                "customer_id": None,
                "items": [
                    {
                        "menu_item_id": "665a1b2c3d4e5f6a7b8c9d0e",
                        "name": "Spicy Lentil Soup",
                        "quantity": 1,
                        "unit_price": 6.50,
                    },
                ],
                "applied_offer_id": "offer-1",
                "subtotal": 6.50,
                "discount": 1.50,
                "total": 5.00,
                "status": "confirmed",
                "notes": "No onions please",
                "created_at": "2026-06-17T12:00:00Z",
                "confirmed_at": "2026-06-17T12:01:00Z",
            }
        },
    )
    session_id: str
    customer_id: str | None = None
    items: list[OrderItem] = []
    applied_offer_id: str | None = None
    subtotal: float = 0.0
    discount: float = 0.0
    total: float = 0.0
    status: OrderStatus = OrderStatus.pending
    notes: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    confirmed_at: datetime | None = None


class OrderCreate(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "session_id": "abc123",
                "items": [
                    {
                        "menu_item_id": "665a1b2c3d4e5f6a7b8c9d0e",
                        "name": "Spicy Lentil Soup",
                        "quantity": 1,
                        "unit_price": 6.50,
                    },
                    {
                        "menu_item_id": "665a1b2c3d4e5f6a7b8c9d1f",
                        "name": "Flat White",
                        "quantity": 1,
                        "unit_price": 4.00,
                    },
                ],
                "notes": "Extra hot",
            }
        },
    )
    session_id: str
    items: list[OrderItem]
    notes: str | None = None


class OrderOut(Order):
    model_config = ConfigDict(populate_by_name=True)
    id: str = Field(alias="_id")
