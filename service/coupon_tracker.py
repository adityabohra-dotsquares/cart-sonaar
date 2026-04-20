# shopper-beats-cart/service/coupon_tracker.py
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import and_, or_
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Optional, Dict, Any

from models.order_coupon import OrderCoupon, DiscountType
from models.coupon_usage import CouponUsage, CouponUsageStatus
from models.cart import Cart
from models.promotion_usage import PromotionUsage
from schemas.coupon_usage import (
    ValidateCouponRequest,
    CalculateFinalAmountRequest,
    MarkCouponUsedRequest,
    ValidateCouponResponse,
    CalculateFinalAmountResponse
)


class CouponTrackerService:
    def __init__(self, db: AsyncSession):
        self.db = db
    
    async def validate_coupon(self, request: ValidateCouponRequest) -> ValidateCouponResponse:
        """Validate coupon for a user and order/cart"""
        # Get coupon
        result = await self.db.execute(
            select(OrderCoupon).where(
                OrderCoupon.code == request.coupon_code,
                OrderCoupon.is_active == True
            )
        )
        coupon = result.scalar_one_or_none()
        
        if not coupon:
            return ValidateCouponResponse(
                is_valid=False,
                message="Invalid coupon code",
                reason="COUPON_NOT_FOUND"
            )
        
        # if coupon.min_order_value and request.base_amount < float(coupon.min_order_value):
        #     raise ValueError(f"Minimum order value of {coupon.min_order_value} required for this coupon. Your order value is {request.base_amount}.")
        # Check dates
        now = datetime.now()
        if not (coupon.start_date <= now <= coupon.end_date):
            return ValidateCouponResponse(
                is_valid=False,
                message="Coupon is expired or not yet active",
                reason="COUPON_EXPIRED"
            )
        
        # Check total usage limit
        if coupon.usage_limit and coupon.times_used >= coupon.usage_limit:
            return ValidateCouponResponse(
                is_valid=False,
                message="Coupon usage limit reached",
                reason="USAGE_LIMIT_REACHED"
            )
        
        # Check per-user limit
        if not await coupon.can_be_used_by_user(request.user_id, self.db):
            return ValidateCouponResponse(
                is_valid=False,
                message="You have already used this coupon",
                reason="USER_LIMIT_REACHED"
            )
        
        # Check if user already has a reservation for this coupon
        existing_reservation = await self.db.execute(
            select(CouponUsage).where(
                CouponUsage.user_id == request.user_id,
                CouponUsage.coupon_code == coupon.code,
                CouponUsage.status == CouponUsageStatus.RESERVED,
                # CouponUsage.reserved_until > now
            )
        )
        if existing_reservation.scalar_one_or_none():
            return ValidateCouponResponse(
                is_valid=False,
                message="You already have this coupon reserved in your cart",
                reason="ALREADY_RESERVED"
            )
        
        # Check for order_id (if revalidating existing order)
        if request.order_id:
            existing_usage = await self.db.execute(
                select(CouponUsage).where(
                    CouponUsage.order_id == request.order_id,
                    CouponUsage.coupon_code == coupon.code,
                    CouponUsage.status.in_([CouponUsageStatus.APPLIED, CouponUsageStatus.USED])
                )
            )
            if existing_usage.scalar_one_or_none():
                return ValidateCouponResponse(
                    is_valid=False,
                    message="Coupon already used for this order",
                    reason="ALREADY_USED_FOR_ORDER"
                )
        
        return ValidateCouponResponse(
            is_valid=True,
            message="Coupon is valid",
            coupon_id=coupon.id,
            coupon_code=coupon.code,
            coupon_name=coupon.name,
            discount_type=coupon.discount_type.value,
            discount_value=coupon.discount_value,
            max_discount=coupon.max_discount_amount
        )
    
    async def calculate_final_amount(self, request: CalculateFinalAmountRequest) -> CalculateFinalAmountResponse:
        """Calculate final amount after coupon discount"""
        # Get coupon
        result = await self.db.execute(
            select(OrderCoupon).where(
                OrderCoupon.id == request.coupon_id,
                OrderCoupon.is_active == True
            )
        )
        coupon = result.scalar_one_or_none()
        
        if not coupon:
            raise ValueError("Coupon not found")
        
        # Calculate discount
        if coupon.min_order_value and request.base_amount < float(coupon.min_order_value):
            raise ValueError(f"Minimum order value of {coupon.min_order_value} required for this coupon. Your order value is {request.base_amount}.")
        discount_amount = coupon.calculate_discount(float(request.base_amount))
        final_amount = Decimal(str(request.base_amount)) - Decimal(str(discount_amount))
        
        if final_amount < 0:
            final_amount = Decimal("0.00")
        
        return CalculateFinalAmountResponse(
            coupon_id=coupon.id,
            coupon_code=coupon.code,
            base_amount=request.base_amount,
            discount_amount=Decimal(str(discount_amount)),
            final_amount=final_amount,
            currency=request.currency,
            discount_type=coupon.discount_type.value,
            discount_value=coupon.discount_value
        )
    
    async def reserve_coupon_for_cart(
        self, 
        coupon_id: str, 
        user_id: str, 
        cart_id: str, 
        base_amount: Decimal
    ) -> CouponUsage:
        """Reserve coupon for a cart (temporary hold)"""
        # Get coupon
        result = await self.db.execute(
            select(OrderCoupon).where(OrderCoupon.id == coupon_id)
        )
        coupon = result.scalar_one_or_none()
        
        if not coupon:
            raise ValueError("Coupon not found")
        
        # Calculate discount
        discount_amount = coupon.calculate_discount(float(base_amount))
        final_amount = base_amount - Decimal(str(discount_amount))
        
        # Create reservation (valid for 30 minutes)
        reserved_until = datetime.now() + timedelta(minutes=30)
        
        coupon_usage = CouponUsage(
            coupon_id=coupon.id,
            coupon_code=coupon.code,
            user_id=user_id,
            cart_id=cart_id,
            base_amount=base_amount,
            discount_amount=Decimal(str(discount_amount)),
            final_amount=final_amount,
            currency="USD",
            status=CouponUsageStatus.RESERVED,
            reserved_at=datetime.now(),
            reserved_until=reserved_until
        )
        
        self.db.add(coupon_usage)
        coupon.current_reservations += 1
        
        await self.db.commit()
        await self.db.refresh(coupon_usage)
        
        return coupon_usage
    
    async def mark_coupon_used(self, request: MarkCouponUsedRequest) -> CouponUsage:
        """Finalize coupon based on payment webhook status"""

        result = await self.db.execute(
            select(CouponUsage).where(
                CouponUsage.user_id == request.user_id,
                CouponUsage.order_id == request.order_id,
                CouponUsage.status.in_([
                    CouponUsageStatus.RESERVED,
                    CouponUsageStatus.APPLIED
                ])
            ).order_by(CouponUsage.created_at.desc())
        )

        coupon_usage = result.scalar_one_or_none()

        if not coupon_usage:
            # important: do NOT raise error
            # many orders won't have coupons
            return None

        status = request.payment_status

        # ---------- SUCCESS ----------
        if status == "used":
            coupon_usage.status = CouponUsageStatus.USED
            coupon_usage.payment_id = request.payment_id
            coupon_usage.used_at = datetime.now()

            # update stats
            result = await self.db.execute(
                select(OrderCoupon).where(OrderCoupon.id == coupon_usage.coupon_id)
            )
            coupon = result.scalar_one_or_none()

            if coupon:
                coupon.times_used += 1
                coupon.total_redemptions += 1
                if coupon.current_reservations > 0:
                    coupon.current_reservations -= 1

        # ---------- CANCEL ----------
        elif status == "cancelled":
            coupon_usage.status = CouponUsageStatus.CANCELLED
            coupon_usage.cancelled_at = datetime.now()

        else:
            return coupon_usage

        await self.db.commit()
        await self.db.refresh(coupon_usage)
        return coupon_usage
    
    async def release_coupon_reservation(self, coupon_usage_id: str):
        """Release coupon reservation (when cart is cleared or coupon removed)"""
        result = await self.db.execute(
            select(CouponUsage).where(CouponUsage.id == coupon_usage_id)
        )
        coupon_usage = result.scalar_one_or_none()
        
        if not coupon_usage:
            return
        
        # Only release if still reserved
        if coupon_usage.status == CouponUsageStatus.RESERVED:
            coupon_usage.status = CouponUsageStatus.CANCELLED
            coupon_usage.cancelled_at = datetime.now()
            
            # Update coupon stats
            result = await self.db.execute(
                select(OrderCoupon).where(OrderCoupon.id == coupon_usage.coupon_id)
            )
            coupon = result.scalar_one_or_none()
            
            if coupon and coupon.current_reservations > 0:
                coupon.current_reservations -= 1
            
            await self.db.commit()
    
    async def track_promotion_usage(
        self,
        promotion_id: str,
        promotion_name: str,
        product_id: str,
        variant_id: Optional[str],
        user_id: Optional[str],
        cart_id: str,
        cart_item_id: str,
        quantity: int,
        unit_price: Decimal,
        discount_per_unit: Decimal
    ) -> PromotionUsage:
        """Track promotion usage for analytics"""
        total_discount = discount_per_unit * quantity
        
        promotion_usage = PromotionUsage(
            promotion_id=promotion_id,
            promotion_name=promotion_name,
            user_id=user_id,
            product_id=product_id,
            variant_id=variant_id,
            cart_id=cart_id,
            cart_item_id=cart_item_id,
            quantity=quantity,
            unit_price=unit_price,
            discount_per_unit=discount_per_unit,
            total_discount=total_discount,
            applied_at=datetime.now()
        )
        
        self.db.add(promotion_usage)
        await self.db.commit()
        await self.db.refresh(promotion_usage)
        
        return promotion_usage
    
    async def get_user_coupon_history(self, user_id: str) -> list[CouponUsage]:
        """Get user's coupon usage history"""
        result = await self.db.execute(
            select(CouponUsage)
            .where(CouponUsage.user_id == user_id)
            .order_by(CouponUsage.created_at.desc())
        )
        
        return result.scalars().all()