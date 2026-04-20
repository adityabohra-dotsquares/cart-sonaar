from pydantic import BaseModel
from typing import List


class PromotionLeaderboardItem(BaseModel):
    promotion_id: str
    promotion_name: str
    count: int


class PromotionDiscountLeaderboardItem(BaseModel):
    promotion_id: str
    promotion_name: str
    total_discount: float


class PromotionSummaryResponse(BaseModel):
    # config stats
    total_promotions: int
    active_promotions: int
    inactive_promotions: int
    expired_promotions: int

    # usage stats
    total_usage: int
    active_usage: int
    converted_usage: int  # order placed

    # financial impact
    total_discount_given: float
    avg_discount_per_use: float

    # leaderboards
    top_used_promotions: List[PromotionLeaderboardItem]
    top_discounted_promotions: List[PromotionDiscountLeaderboardItem]

class PromotionTopProductItem(BaseModel):
    product_id: str
    usage_count: int


class PromotionPerformanceResponse(BaseModel):
    promotion_id: str
    promotion_name: str
    is_active: bool

    total_usage: int
    active_in_carts: int
    converted_to_orders: int

    total_discount_given: float
    avg_discount_per_use: float

    top_products: List[PromotionTopProductItem]