from pydantic import BaseModel
from typing import List, Optional
from datetime import datetime


# ===============================
# SUMMARY
# ===============================
class WishlistTopProduct(BaseModel):
    product_id: str
    count: int


class WishlistSummaryResponse(BaseModel):
    total_wishlists: int
    user_wishlists: int
    guest_wishlists: int

    total_items_saved: int
    unique_products_wished: int
    out_of_stock_items: int

    top_products: List[WishlistTopProduct]


# ===============================
# LIST ITEM
# ===============================
class WishlistItemResponse(BaseModel):
    id: str
    product_id: Optional[str]
    variant_id: Optional[str]
    product_name: Optional[str]

    price: Optional[float]
    available_stock: Optional[int]
    is_active: bool

    created_at: Optional[datetime]
    updated_at: Optional[datetime]


class WishlistResponseItem(BaseModel):
    wishlist_id: str
    user_id: Optional[str]
    session_id: Optional[str]
    created_at: Optional[datetime]

    total_items: int
    items: List[WishlistItemResponse]


class WishlistListResponse(BaseModel):
    total: int
    page: int
    limit: int
    wishlists: List[WishlistResponseItem]
