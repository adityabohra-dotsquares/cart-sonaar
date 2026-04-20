# shopper-beats-cart/schemas/applied_discount.py
from pydantic import BaseModel
from typing import Optional
from datetime import datetime
from decimal import Decimal
import enum


class DiscountAppliedOn(str, enum.Enum):
    ITEM = "item"
    ORDER = "order"


class AppliedDiscountResponse(BaseModel):
    id: str
    cart_id: str
    applied_on: DiscountAppliedOn
    
    # Item info (if item discount)
    cart_item_id: Optional[str]
    product_id: Optional[str]
    
    # Discount source
    promotion_id: Optional[str]
    coupon_id: Optional[str]
    coupon_code: Optional[str]
    
    # Discount details
    discount_type: str
    discount_value: Decimal
    discount_amount: Decimal
    original_price: Decimal
    discounted_price: Decimal
    
    # Status
    is_active: bool
    
    applied_at: datetime
    removed_at: Optional[datetime]
    
    class Config:
        from_attributes = True
        json_encoders = {
            Decimal: lambda v: float(v)
        }