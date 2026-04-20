from datetime import datetime
from typing import Optional, List
from pydantic import BaseModel


# SUMMARY RESPONSE
class AdminCartSummaryResponse(BaseModel):
    total_carts: int
    user_carts: int
    guest_carts: int

    carts_with_coupon: int
    carts_with_promotions: int

    total_cart_value: float
    average_cart_value: float

    high_value_carts: int
    carts_with_shipping_issues: int


# SEARCH FILTER OBJECT
class AdminCartSearchFilters(BaseModel):
    user_id: Optional[str] = None
    session_token: Optional[str] = None

    min_total: Optional[float] = None
    max_total: Optional[float] = None

    has_coupon: Optional[bool] = None
    has_promotions: Optional[bool] = None

    postcode: Optional[str] = None
    shipping_failed: Optional[bool] = None

    created_from: Optional[str] = None
    created_to: Optional[str] = None
    updated_from: Optional[str] = None
    updated_to: Optional[str] = None

    page: int = 1
    limit: int = 20

    def normalize(self):
        if self.limit > 100:
            self.limit = 100

        if self.limit <= 0:
            self.limit = 20

        if self.page <= 0:
            self.page = 1


# LIST RESPONSE ITEM
class AdminCartListItem(BaseModel):
    id: str
    user_id: Optional[str]
    session_token: Optional[str]

    total_price: float
    items_total: float
    shipping: float
    tax: float

    has_coupon: bool
    has_promotions: bool
    postcode: Optional[str]

    total_items: int
    shipping_failed: bool

    created_at: Optional[datetime]
    updated_at: Optional[datetime]


# LIST RESPONSE
class AdminCartListResponse(BaseModel):
    total: int
    page: int
    limit: int
    carts: List[AdminCartListItem]

class AdminAbandonedCartItem(BaseModel):
    id: str
    user_id: Optional[str]
    session_token: Optional[str]

    total_price: float
    total_items: int

    has_coupon: bool
    has_promotions: bool

    postcode: Optional[str]

    minutes_inactive: int

    created_at: Optional[datetime]
    updated_at: Optional[datetime]


# ABANDONED RESPONSE
class AdminAbandonedCartResponse(BaseModel):
    total: int
    threshold_minutes: int
    carts: List[AdminAbandonedCartItem]



class AdminCartItemDetail(BaseModel):
    id: str
    product_id: str
    variant_id: Optional[str]
    product_name: Optional[str]

    quantity: int
    unit_price: float
    original_price: float
    final_price: float

    promotion_name: Optional[str]
    promotion_discount: float

    is_shippable: bool
    is_active: bool


class AdminAppliedDiscount(BaseModel):
    id: str
    applied_on: str

    discount_type: str
    discount_value: float
    discount_amount: float

    original_price: float
    discounted_price: float

    coupon_code: Optional[str]
    promotion_id: Optional[str]
    coupon_id: Optional[str]

    applied_at: Optional[datetime]


class AdminCartDetailResponse(BaseModel):
    id: str
    user_id: Optional[str]
    session_token: Optional[str]

    items_total: float
    items_discount: float
    coupon_discount: float
    shipping: float
    tax: float
    total_price: float

    has_coupon: bool
    has_promotions: bool
    applied_coupon_code: Optional[str]

    created_at: datetime
    updated_at: datetime

    items: List[AdminCartItemDetail]
    applied_discounts: List[AdminAppliedDiscount]


class AdminLiveDiscountCartItem(BaseModel):
    cart_id: str
    user_id: Optional[str]
    session_token: Optional[str]

    cart_total: float
    total_discount: float
    coupon_discount: float
    promotion_discount: float
    final_total: float

    total_items: int

    created_at: datetime
    updated_at: datetime


class AdminLiveDiscountCartResponse(BaseModel):
    total_carts: int
    total_discount_locked: float
    total_cart_value_locked: float
    carts: List[AdminLiveDiscountCartItem]