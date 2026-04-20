# schemas/wishlist.py

from pydantic import BaseModel, Field
from typing import Optional, List
from datetime import datetime


class WishlistCreate(BaseModel):
    user_id: Optional[str] = None
    product_id: Optional[str] = None
    session_id: Optional[str] = None
    variant_id: Optional[str] = None


class WishlistItemOut(BaseModel):
    id: str
    product_id: Optional[str]
    variant_id: Optional[str]
    price: Optional[float]
    cost_price: Optional[float] = Field(None, alias="rrp_price")
    variant_attributes: Optional[list]
    images: Optional[list]
    product_name: Optional[str]
    available_stock: Optional[int] = None
    is_active: Optional[bool] = True
    sku: Optional[str] = None
    unique_code: Optional[str] = None
    created_at: Optional[datetime]
    updated_at: Optional[datetime]
    model_config = {
        "from_attributes": True,
        "populate_by_name": True,
        "validate_by_name": True,
    }


class WishlistOut(BaseModel):
    id: str
    user_id: Optional[str]
    session_id: Optional[str]
    created_at: datetime
    items: list[WishlistItemOut]

    model_config = {"from_attributes": True}
