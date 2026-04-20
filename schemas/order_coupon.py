# shopper-beats-cart/schemas/order_coupon.py
from pydantic import BaseModel, Field, model_validator
from typing import Optional, List
from datetime import datetime
from decimal import Decimal
from models.item_promotion import DiscountType


class OrderCouponCreate(BaseModel):
    code: str = Field(..., min_length=3, max_length=50)
    name: str = Field(..., min_length=1, max_length=255)
    description: Optional[str] = Field(None, max_length=500)
    
    discount_type: DiscountType  # Reuse from item_promotion
    discount_value: Decimal = Field(..., gt=0)
    max_discount_amount: Optional[Decimal] = Field(None, ge=0)
    
    # Eligibility
    min_order_value: Optional[Decimal] = Field(None, ge=0)
    applicable_categories: Optional[List[str]] = None
    applicable_brands:     Optional[List[str]] = None
    applicable_products:   Optional[List[str]] = None
    excluded_products:     Optional[List[str]] = None
    
    # Validity
    start_date: datetime
    end_date: datetime
    
    # Usage Limits
    usage_limit: Optional[int] = Field(None, ge=1)
    per_user_limit: Optional[int] = Field(None, ge=1)
    
    is_active: bool = True
    
    @model_validator(mode="after")
    def validate_coupon(self):
        if self.start_date >= self.end_date:
            raise ValueError("start_date must be before end_date")
        
        # Percentage validation
        if self.discount_type == DiscountType.PERCENTAGE:
            if float(self.discount_value) > 100:
                raise ValueError("Percentage discount cannot exceed 100%")
            if not self.max_discount_amount:
                raise ValueError("max_discount_amount is required for percentage discounts")
        
        return self


class OrderCouponUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=255)
    description: Optional[str] = Field(None, max_length=500)
    code: Optional[str] = Field(None, min_length=3, max_length=50)
    
    discount_type: Optional[DiscountType] = None
    discount_value: Optional[Decimal] = Field(None, gt=0)
    max_discount_amount: Optional[Decimal] = Field(None, ge=0)
    
    min_order_value: Optional[Decimal] = Field(None, ge=0)
    applicable_categories: Optional[List[str]] = None
    applicable_brands:     Optional[List[str]] = None
    applicable_products:   Optional[List[str]] = None
    excluded_products:     Optional[List[str]] = None

    start_date: Optional[datetime] = None
    end_date: Optional[datetime] = None
    
    usage_limit: Optional[int] = Field(None, ge=1)
    per_user_limit: Optional[int] = Field(None, ge=1)
    
    is_active: Optional[bool] = None
    
    @model_validator(mode="after")
    def validate_update(self):
        # Date validation
        if self.start_date and self.end_date and self.start_date >= self.end_date:
            raise ValueError("start_date must be before end_date")
        
        # Percentage validation
        if (self.discount_type == DiscountType.PERCENTAGE and 
            self.discount_value and 
            float(self.discount_value) > 100):
            raise ValueError("Percentage discount cannot exceed 100%")
        
        return self


# Response Schemas
class OrderCouponResponse(BaseModel):
    id: str
    code: str
    name: str
    description: Optional[str] = None

    discount_type: DiscountType
    discount_value: Decimal
    max_discount_amount: Optional[Decimal] = None

    min_order_value: Optional[Decimal] = None
    applicable_categories: Optional[List[str]] = None
    applicable_brands:     Optional[List[str]] = None
    applicable_products:   Optional[List[str]] = None
    excluded_products:     Optional[List[str]] = None

    start_date: datetime
    end_date: datetime

    usage_limit: Optional[int] = None
    per_user_limit: Optional[int] = None
    times_used: int

    is_active: bool
    is_valid: bool  # Computed field

    created_at: datetime
    updated_at: Optional[datetime] = None
    created_by: Optional[str] = None
    updated_by: Optional[str] = None
    
    class Config:
        from_attributes = True
        json_encoders = {
            Decimal: lambda v: float(v)
        }


# Validation Schemas
class CouponApplyRequest(BaseModel):
    coupon_code: str


class CouponValidationRequest(BaseModel):
    coupon_code: str
    cart_total: Decimal
    product_ids: List[str] = []
    category_ids: List[str] = []


class CouponValidationResponse(BaseModel):
    is_valid: bool
    message: str
    coupon: Optional[OrderCouponResponse] = None
    discount_amount: Optional[Decimal] = None
    applicable_cart_total: Optional[Decimal] = None


class BulkCouponResult(BaseModel):
    success_count: int
    failed_count: int
    total_count: int
    failed_coupons: List[dict] = []