# shopper-beats-cart/schemas/cart.py
from pydantic import BaseModel, Field, computed_field
from typing import List, Optional, Dict, Any
from datetime import datetime
from decimal import Decimal


class CartItemInput(BaseModel):
    product_id: str
    quantity: int = Field(1, ge=1)
    variant_id: Optional[str] = None


class AddToCartRequest(BaseModel):
    items: List[CartItemInput]
    postcode: Optional[str] = None

class ImageResponse(BaseModel):
    id: Optional[str] = None
    is_main: Optional[bool] = None
    image_url: Optional[str] = None
    image_order: Optional[int] = None
    
    class Config:
        from_attributes = True


class CartItemResponse(BaseModel):
    id: str
    
    # Price Details
    unit_price: Decimal
    original_price: Decimal
    discount_per_unit: Decimal = Decimal("0.00")
    discounted_unit_price: Decimal
    final_price: Decimal
    
    # Promotion Info - SIMPLIFY
    applied_promotion_id: Optional[str] = None  
    applied_promotion_name: Optional[str] = None  
    promotion_discount: Decimal = Decimal("0.00")
    handling_time_days: Optional[int] = None
    ean_code: Optional[str] = None
    ships_from_location: Optional[str] = None
    
    
    @computed_field
    def promotion_savings(self) -> Decimal:
        # Calculate: original_price - final_price
        return self.original_price - self.final_price
    # Product Info
    product_name: str
    variant_attributes: Optional[List[Dict[str, Any]]] = None
    available_stock: Optional[int] = None
    # images: Optional[List[ImageResponse]] = None
    tags: Optional[List[str]] = None
    sku: Optional[str] = None
    unique_code: Optional[str] = None
    vendor_id: Optional[str] = None
    cost_price: Optional[Decimal] = Field(None, alias="rrp_price_snapshot")
    shipping_cost: Decimal = Decimal("0.00")
    is_shippable: bool = True
    is_active: bool = True
    created_at: datetime
    updated_at: Optional[datetime]
    
    class Config:
        from_attributes = True
        populate_by_name = True


# Cart-level Coupon Info
class AppliedCouponInfo(BaseModel):
    has_coupon: Optional[str] = None
    applied_coupon_code: Optional[str] = None
    coupon_discount: Decimal = Decimal("0.00")  



class CartSummary(BaseModel):
    items_count: int = 0
    items_total: Decimal = Decimal("0.00")  # Sum of all items before discounts
    items_discount: Decimal = Decimal("0.00")  # Total discount from promotions
    subtotal: Decimal = Decimal("0.00")  # items_total - items_discount
    coupon_discount: Decimal = Decimal("0.00")  # Discount from coupon
    shipping: Decimal = Decimal("0.00")
    tax: Decimal = Decimal("0.00")
    total_price: Decimal = Decimal("0.00")  # Final payable
    
    # Status flags
    has_promotions: bool = False
    has_coupon: bool = False
    discount_conflict: bool = False  # True if both promotion and coupon attempted


class CartResponse(BaseModel):
    id: str
    user_id: Optional[str]
    session_token: Optional[str]
    postcode: Optional[str] = None
    items: List[CartItemResponse] = []
    has_coupon: bool = None
    applied_coupon_code: Optional[str] = None
    coupon_discount: Decimal = Decimal("0.00")
    
    items_total: Decimal = Decimal("0.00")
    items_discount: Decimal = Decimal("0.00")
    subtotal: Decimal = Decimal("0.00")
    shipping: Decimal = Decimal("0.00")
    tax: Decimal = Decimal("0.00")
    total_price: Decimal = Decimal("0.00")
    has_promotions: bool = False
    
    created_at: datetime
    # updated_at: Optional[datetime]
    
    class Config:
        from_attributes = True


class DeliveryOption(BaseModel):
    type: str
    estimated_days: int
    cost: Decimal
    available: bool


class DeliveryResponse(BaseModel):
    pincode: str
    deliverable: bool
    options: List[DeliveryOption] = []