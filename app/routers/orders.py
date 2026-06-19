from fastapi import APIRouter, HTTPException, Query, Request

from app.limiter import limiter
from app.models.order import OrderCreate, OrderStatus
from app.services.order_service import (
    create_order,
    get_order_by_id,
    get_orders_by_session,
    update_order_status,
)

router = APIRouter()


@router.post(
    "",
    status_code=201,
    summary="Place an order",
    description="Submit a new order with one or more items. The order is sent to the cafe-01 API and queued for preparation.",
    response_description="The created order",
    responses={
        201: {
            "description": "Order created",
            "content": {
                "application/json": {
                    "example": {
                        "_id": "ord-abc123",
                        "session_id": "abc123",
                        "items": [
                            {
                                "menu_item_id": "665a1b2c3d4e5f6a7b8c9d0e",
                                "name": "Spicy Lentil Soup",
                                "quantity": 1,
                                "unit_price": 6.50,
                            },
                        ],
                        "subtotal": 6.50,
                        "discount": 0.0,
                        "total": 6.50,
                        "status": "pending",
                        "notes": "",
                        "created_at": "2026-06-17T12:00:00Z",
                        "confirmed_at": None,
                    }
                }
            },
        }
    },
)
@limiter.limit("20/minute")
async def place_order(request: Request, body: OrderCreate):  # noqa: ARG001
    order = await create_order(
        session_id=body.session_id,
        items=body.items,
        notes=body.notes,
    )
    return order


@router.get(
    "/{order_id}",
    summary="Get an order by ID",
    description="Retrieve the details of a specific order using its unique identifier.",
    response_description="The requested order",
    responses={
        200: {
            "description": "Order found",
            "content": {
                "application/json": {
                    "example": {
                        "_id": "ord-abc123",
                        "session_id": "abc123",
                        "items": [
                            {
                                "menu_item_id": "665a1b2c3d4e5f6a7b8c9d0e",
                                "name": "Spicy Lentil Soup",
                                "quantity": 1,
                                "unit_price": 6.50,
                            },
                        ],
                        "subtotal": 6.50,
                        "discount": 0.0,
                        "total": 6.50,
                        "status": "confirmed",
                        "notes": "No onions",
                        "created_at": "2026-06-17T12:00:00Z",
                        "confirmed_at": "2026-06-17T12:01:00Z",
                    }
                }
            },
        },
        404: {
            "description": "Order not found",
            "content": {"application/json": {"example": {"detail": "Order not found"}}},
        },
    },
)
async def get_order(order_id: str):
    order = await get_order_by_id(order_id)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    return order


@router.get(
    "",
    summary="List orders by session",
    description="Retrieve all orders placed under a given session ID, ordered by creation date descending.",
    response_description="List of orders for the session",
    responses={
        200: {
            "description": "Orders list",
            "content": {
                "application/json": {
                    "example": [
                        {
                            "_id": "ord-abc123",
                            "session_id": "abc123",
                            "items": [
                                {
                                    "menu_item_id": "665a1b2c3d4e5f6a7b8c9d0e",
                                    "name": "Spicy Lentil Soup",
                                    "quantity": 1,
                                    "unit_price": 6.50,
                                }
                            ],
                            "subtotal": 6.50,
                            "discount": 0.0,
                            "total": 6.50,
                            "status": "confirmed",
                            "notes": "",
                            "created_at": "2026-06-17T12:00:00Z",
                            "confirmed_at": "2026-06-17T12:01:00Z",
                        }
                    ]
                }
            },
        }
    },
)
async def list_orders(session_id: str = Query(pattern=r"^[a-zA-Z0-9_-]+$")):
    orders = await get_orders_by_session(session_id)
    return orders


@router.patch(
    "/{order_id}/status",
    summary="Update order status",
    description="Update the status of an existing order (e.g. from 'pending' to 'confirmed' or 'ready').",
    response_description="The updated order",
    responses={
        200: {
            "description": "Status updated",
            "content": {
                "application/json": {
                    "example": {
                        "_id": "ord-abc123",
                        "session_id": "abc123",
                        "items": [
                            {
                                "menu_item_id": "665a1b2c3d4e5f6a7b8c9d0e",
                                "name": "Spicy Lentil Soup",
                                "quantity": 1,
                                "unit_price": 6.50,
                            }
                        ],
                        "subtotal": 6.50,
                        "discount": 0.0,
                        "total": 6.50,
                        "status": "ready",
                        "notes": "",
                        "created_at": "2026-06-17T12:00:00Z",
                        "confirmed_at": "2026-06-17T12:01:00Z",
                    }
                }
            },
        },
        404: {
            "description": "Order not found",
            "content": {"application/json": {"example": {"detail": "Order not found"}}},
        },
    },
)
async def set_order_status(order_id: str, status: OrderStatus):
    order = await update_order_status(order_id, status)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    return order
