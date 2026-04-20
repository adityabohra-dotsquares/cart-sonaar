# apis/v1/order.py
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlalchemy.future import select
from datetime import datetime
import uuid

from deps import get_db
from service.cart import get_cart
from service.discount_service import DiscountService
from utils.product_client import get_product_info
from JWTMiddleware import get_current_user
from models.cart import Cart

router = APIRouter()


@router.post("/validate-before-payment")
async def validate_before_payment(
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: dict | None = Depends(get_current_user),
):
    """
    Final validation before payment
    - Checks all items, prices, discounts are valid
    - Returns final payable amount
    """
    # 1. Get cart
    session_token = request.cookies.get("cart_session")
    user_id = user.get("user_id") if user else None
    
    cart = await get_cart(db, user_id=user_id, session_token=session_token)
    if not cart:
        raise HTTPException(status_code=404, detail="Cart not found")
    
    # 2. Re-validate ALL promotions
    discount_service = DiscountService(db)
    await discount_service.apply_promotions_to_cart(cart)
    
    # 3. Re-validate coupon (if applied)
    coupon_valid = True
    coupon_message = None
    
    if cart.has_coupon and cart.applied_coupon_code:
        from service.coupon_tracker import CouponTrackerService
        from schemas.coupon_usage import ValidateCouponRequest
        
        tracker = CouponTrackerService(db)
        
        # Create validation request - order_id optional for cart validation
        validation_req = ValidateCouponRequest(
            coupon_code=cart.applied_coupon_code,
            user_id=user_id or f"guest_{session_token}",
            cart_id=cart.id,
            order_id=None  
        )
        
        validation_result = await tracker.validate_coupon(validation_req)
        coupon_valid = validation_result.is_valid
        coupon_message = validation_result.message
        
        if not coupon_valid:
            # Remove invalid coupon
            await discount_service.remove_coupon_from_cart(cart)
    
    # 4. Recalculate totals
    await discount_service.recalculate_cart_totals(cart)
    await db.commit()
    
    refreshed_cart = await db.execute(
        select(Cart)
        .options(selectinload(Cart.items))
        .where(Cart.id == cart.id)
    )
    cart = refreshed_cart.scalar_one_or_none()
    
    # 5. Validate stock for each item
    out_of_stock_items = []
    for item in cart.items:
        product_data = await get_product_info(item.product_id)
        
        if product_data:
            # Handle variant stock if variant_id exists
            if item.variant_id and product_data.get("variants"):
                for variant in product_data["variants"]:
                    if variant.get("id") == item.variant_id:
                        stock = variant.get("stock", 0)
                        break
                else:
                    stock = 0
            else:
                stock = product_data.get("stock", 0)
            
            if stock < item.quantity:
                out_of_stock_items.append({
                    "product_id": item.product_id,
                    "variant_id": item.variant_id,
                    "product_name": item.product_name,
                    "requested": item.quantity,
                    "available": stock
                })
    
    # 6. Return validation result
    return {
        "valid": len(out_of_stock_items) == 0 and coupon_valid,
        "cart_id": cart.id,
        "user_id": user_id,
        "items_count": len(cart.items),
        "stock_validation": {
            "all_in_stock": len(out_of_stock_items) == 0,
            "out_of_stock_items": out_of_stock_items
        },
        "discount_validation": {
            "has_promotions": cart.has_promotions,
            "has_coupon": cart.has_coupon,
            "coupon_valid": coupon_valid,
            "coupon_message": coupon_message,
            "applied_coupon_code": cart.applied_coupon_code if cart.has_coupon else None
        },
        "final_amounts": {
            "items_total": float(cart.items_total),
            "items_discount": float(cart.items_discount),
            "subtotal": float(cart.subtotal),
            "coupon_discount": float(cart.coupon_discount),
            "shipping": float(cart.shipping),
            "tax": float(cart.tax),
            "total_payable": float(cart.total_price)
        },
        "items_summary": [
            {
                "product_id": item.product_id,
                "variant_id": item.variant_id,
                "product_name": item.product_name,
                "quantity": item.quantity,
                "unit_price": float(item.unit_price),
                "discount_per_unit": float(item.discount_per_unit),
                "final_price": float(item.final_price),
                "promotion_applied": item.applied_promotion_name
            }
            for item in cart.items
        ],
        "timestamp": datetime.now().isoformat(),
        "validation_id": str(uuid.uuid4())
    }