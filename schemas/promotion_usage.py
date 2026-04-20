# shopper-beats-cart/schemas/promotion_usage.py
from pydantic import BaseModel
from typing import Optional
from datetime import datetime
from decimal import Decimal


class PromotionUsageResponse(BaseModel):
    id: str
    promotion_id: str
    promotion_name: str
    
    user_id: Optional[str]
    product_id: str
    variant_id: Optional[str]
    
    cart_id: Optional[str]
    cart_item_id: Optional[str]
    order_id: Optional[str]
    
    # quantity: int
    # unit_price: Decimal
    # discount_per_unit: Decimal
    # total_discount: Decimal
    
    is_active: bool
    
    applied_at: datetime
    order_placed_at: Optional[datetime]
    
    created_at: datetime
    updated_at: Optional[datetime]
    
    class Config:
        from_attributes = True