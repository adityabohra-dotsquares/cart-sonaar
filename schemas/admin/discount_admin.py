from pydantic import BaseModel
from typing import List


class TopCouponDiscountItem(BaseModel):
    coupon_code: str
    total_discount: float


class TopPromotionDiscountItem(BaseModel):
    promotion_id: str
    promotion_name: str
    total_discount: float


class DiscountFinancialSummaryResponse(BaseModel):
    # overall
    total_discount_given: float
    today_discount_given: float
    avg_discount_per_use: float
    avg_discount_per_cart: float

    # split
    coupon_discount_total: float
    promotion_discount_total: float

    # leaderboards
    top_coupon_discounts: List[TopCouponDiscountItem]
    top_promotion_discounts: List[TopPromotionDiscountItem]
