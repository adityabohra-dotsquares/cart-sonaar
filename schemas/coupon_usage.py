# shopper-beats-cart/schemas/coupon_usage.py
from pydantic import BaseModel, Field
from typing import Optional
from datetime import datetime
from decimal import Decimal
import enum


class CouponUsageStatus(str, enum.Enum):
    RESERVED = "reserved"
    APPLIED = "applied"
    USED = "used"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


# Request Schemas
class ValidateCouponRequest(BaseModel):
    coupon_code: str = Field(..., min_length=3, max_length=50)
    user_id: str
    order_id: Optional[str] = None  # For existing orders
    cart_id: Optional[str] = None   # For carts


class CalculateFinalAmountRequest(BaseModel):
    coupon_id: str
    base_amount: Decimal = Field(..., gt=0)
    currency: str = Field("USD", min_length=3, max_length=3)


class MarkCouponUsedRequest(BaseModel):
    payment_id: str
    order_id: str
    user_id: str
    payment_status: str


# Response Schemas
class ValidateCouponResponse(BaseModel):
    is_valid: bool
    message: str
    coupon_id: Optional[str] = None
    coupon_code: Optional[str] = None
    coupon_name: Optional[str] = None
    discount_type: Optional[str] = None
    discount_value: Optional[Decimal] = None
    max_discount: Optional[Decimal] = None
    reason: Optional[str] = None  # If invalid


class CalculateFinalAmountResponse(BaseModel):
    coupon_id: str
    coupon_code: str
    base_amount: Decimal
    discount_amount: Decimal
    final_amount: Decimal
    currency: str
    discount_type: str
    discount_value: Decimal


class CouponUsageResponse(BaseModel):
    id: str
    coupon_id: str
    coupon_code: str
    user_id: str
    order_id: Optional[str]
    payment_id: Optional[str]
    
    base_amount: Decimal
    discount_amount: Decimal
    final_amount: Decimal
    currency: str
    
    status: CouponUsageStatus
    is_active: bool
    
    reserved_at: Optional[datetime]
    reserved_until: Optional[datetime]
    applied_at: Optional[datetime]
    used_at: Optional[datetime]
    
    created_at: datetime
    updated_at: Optional[datetime]
    
    class Config:
        from_attributes = True