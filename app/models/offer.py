from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict, Field


class Offer(BaseModel):
    title: str
    type: str  # "combo" | "discount" | "bundle"
    description: str
    discount_percent: float = 0.0
    applicable_item_ids: list[str] = []
    applicable_categories: list[str] = []
    min_items: int = 1
    free_item_id: str | None = None
    active: bool = True
    valid_from: datetime = Field(default_factory=lambda: datetime.now(UTC))
    valid_until: datetime


class OfferOut(Offer):
    model_config = ConfigDict(populate_by_name=True)
    id: str = Field(alias="_id")
