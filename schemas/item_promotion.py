# shopper-beats-cart/schemas/item_promotion.py
from pydantic import BaseModel, Field, model_validator
from typing import Optional, List
from datetime import datetime
from decimal import Decimal
import enum


class DiscountType(str, enum.Enum):
    PERCENTAGE = "percentage"
    FIXED = "fixed"


# Request Schemas
class ItemPromotionCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    description: Optional[str] = Field(None, max_length=500)

    discount_type: DiscountType
    discount_value: Decimal = Field(..., gt=0)

    # Eligibility — all optional. Empty = applies to all products.
    applicable_products:   Optional[List[str]] = None
    applicable_categories: Optional[List[str]] = None
    applicable_brands:     Optional[List[str]] = None

    # Conditions
    min_quantity: int = Field(1, ge=1)
    max_quantity: Optional[int] = Field(None, ge=1)
    min_order_value: Optional[Decimal] = Field(None, ge=0)

    # Validity
    start_date: datetime
    end_date: datetime

    # Usage Limits
    usage_limit: Optional[int] = Field(None, ge=1)
    per_user_limit: Optional[int] = Field(None, ge=1)

    # Priority (higher = applied first)
    priority: int = Field(1, ge=1, le=10)
    is_active: bool = True

    @model_validator(mode="after")
    def validate_promotion(self):
        if self.start_date >= self.end_date:
            raise ValueError("start_date must be before end_date")

        if self.discount_type == DiscountType.PERCENTAGE and float(self.discount_value) > 100:
            raise ValueError("Percentage discount cannot exceed 100%")

        if self.max_quantity and self.min_quantity > self.max_quantity:
            raise ValueError("min_quantity cannot be greater than max_quantity")

        return self


class ItemPromotionUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=255)
    description: Optional[str] = Field(None, max_length=500)

    discount_type: Optional[DiscountType] = None
    discount_value: Optional[Decimal] = Field(None, gt=0)

    applicable_products:   Optional[List[str]] = None
    applicable_categories: Optional[List[str]] = None
    applicable_brands:     Optional[List[str]] = None

    min_quantity: Optional[int] = Field(None, ge=1)
    max_quantity: Optional[int] = Field(None, ge=1)
    min_order_value: Optional[Decimal] = Field(None, ge=0)

    start_date: Optional[datetime] = None
    end_date: Optional[datetime] = None

    usage_limit: Optional[int] = Field(None, ge=1)
    per_user_limit: Optional[int] = Field(None, ge=1)

    priority: Optional[int] = Field(None, ge=1, le=10)
    is_active: Optional[bool] = None

    @model_validator(mode="after")
    def validate_update(self):
        if self.start_date and self.end_date and self.start_date >= self.end_date:
            raise ValueError("start_date must be before end_date")

        if (self.discount_type == DiscountType.PERCENTAGE and
                self.discount_value and
                float(self.discount_value) > 100):
            raise ValueError("Percentage discount cannot exceed 100%")

        if (self.min_quantity and self.max_quantity and
                self.min_quantity > self.max_quantity):
            raise ValueError("min_quantity cannot be greater than max_quantity")

        return self


# Response Schemas
class ItemPromotionResponse(BaseModel):
    id: str
    name: str
    description: Optional[str] = None

    discount_type: DiscountType
    discount_value: Decimal

    applicable_products:   Optional[List[str]] = None
    applicable_categories: Optional[List[str]] = None
    applicable_brands:     Optional[List[str]] = None

    min_quantity: int
    max_quantity: Optional[int] = None
    min_order_value: Optional[Decimal] = None

    start_date: datetime
    end_date: datetime

    usage_limit: Optional[int] = None
    per_user_limit: Optional[int] = None
    times_used: int

    priority: int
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


class PromotionValidationRequest(BaseModel):
    product_id: str
    category_id: Optional[str] = None
    brand_id: Optional[str] = None
    quantity: int = 1
    unit_price: Decimal


class PromotionValidationResponse(BaseModel):
    applicable: bool
    message: Optional[str] = None
    promotion: Optional[ItemPromotionResponse] = None
    discount_per_unit: Optional[Decimal] = None
    discounted_price: Optional[Decimal] = None


class BulkPromotionResult(BaseModel):
    success_count: int
    failed_count: int
    total_count: int
    successful_promotions: List[ItemPromotionResponse] = []
    failed_promotions: List[dict] = []

    class Config:
        json_encoders = {
            Decimal: lambda v: float(v)
        }


class AsyncImportResponse(BaseModel):
    job_id: str
    celery_task_id: str
    status: str
    message: str
    gcs_path: Optional[str] = None

