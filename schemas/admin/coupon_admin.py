from pydantic import BaseModel
from typing import List, Optional
from datetime import datetime


class CouponLeaderboardItem(BaseModel):
    coupon_code: str
    count: int


class CouponSummaryResponse(BaseModel):
    # coupon config stats
    total_coupons: int
    active_coupons: int
    inactive_coupons: int
    expired_coupons: int

    # lifecycle stats
    total_reserved: int
    total_applied: int
    total_used: int
    total_cancelled: int
    total_expired: int

    # reservation pressure
    active_reservations: int
    expired_reservations: int

    # leaderboards
    top_used_coupons: List[CouponLeaderboardItem]
    top_reserved_coupons: List[CouponLeaderboardItem]

class CouponReservationItem(BaseModel):
    coupon_code: str
    user_id: str
    cart_id: Optional[str]

    reserved_at: Optional[datetime]
    reserved_until: Optional[datetime]

    minutes_reserved: int
    is_expired: bool
    reservation_state: str

    cart_total: float


class CouponReservationResponse(BaseModel):
    total: int
    reservations: List[CouponReservationItem]

class CouponHealthResponse(BaseModel):
    coupon_id: str
    coupon_code: str
    name: str

    is_active: bool
    start_date: datetime
    end_date: datetime

    usage_limit: Optional[int]
    per_user_limit: Optional[int]
    remaining_uses: Optional[int]

    total_reserved: int
    total_applied: int
    total_used: int
    total_cancelled: int
    total_expired: int

    currently_reserved: int
    active_in_carts: int

    conversion_rate: float
    total_discount_given: float

class UserCouponHistoryItem(BaseModel):
    coupon_code: str
    status: str
    cart_id: Optional[str]
    reserved_at: Optional[datetime]
    used_at: Optional[datetime]
    expired: bool


class UserPromotionHistoryItem(BaseModel):
    promotion_id: str
    promotion_name: str
    product_id: str
    cart_id: Optional[str]
    order_id: Optional[str]
    applied_at: Optional[datetime]


class UserDiscountSummaryResponse(BaseModel):
    user_id: Optional[str]
    session_token: Optional[str]

    total_discount_received: float
    total_coupon_discount: float
    total_promotion_discount: float

    active_cart_discount: float
    active_reserved_coupons: int

    coupons: List[UserCouponHistoryItem]
    promotions: List[UserPromotionHistoryItem]
