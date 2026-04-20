# shopper-beats-cart/apis/v1/cart.py
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession
from deps import get_db
from service.cart import (
    get_cart,
    get_or_create_session_token,
    remove_item_from_cart,
    create_cart,
    add_item_to_cart_variant,
    find_cart_item,
    get_cart_with_time,
)
from service.shipping_service import ShippingService
from schemas.cart import (
    CartResponse,
    DeliveryOption,
    DeliveryResponse,
    AddToCartRequest,
)
from schemas.order_coupon import CouponApplyRequest
from models.cart import Cart, CartItem
from sqlalchemy import select, delete
from fastapi import Query
from JWTMiddleware import get_current_user
from service.discount_service import DiscountService
from decimal import Decimal
from utils.cart_pricing_service import handle_postcode_and_shipping
from service.cart import merge_guest_cart
import uuid

router = APIRouter()


@router.get("/get-cart")
async def read_cart(
    request: Request,
    response: Response,
    user_id: str | None = None,
    db: AsyncSession = Depends(get_db),
    user: dict | None = Depends(get_current_user),
    sort_dir: str = Query("desc"),
    postcode: str | None = Query(None),
):
    request_id = str(uuid.uuid4())[:6]

    session_token = request.cookies.get("cart_session")
    current_user_id = user.get("user_id") if user else None

    # auto merge after login
    if current_user_id and session_token:
        await merge_guest_cart(db, session_token, current_user_id)
        response.delete_cookie("cart_session")
        session_token = None

    # Determine user_id from JWT token if available
    current_user_id = None
    if user and user.get("user_id"):
        current_user_id = user["user_id"]

    # Determine user_id from JWT token if available
    current_user_id = None
    if user and user.get("user_id"):
        current_user_id = user["user_id"]

    cart = await get_cart_with_time(
        db, current_user_id, session_token=session_token, sort_dir=sort_dir
    )
    if not cart:
        raise HTTPException(status_code=404, detail="Cart not found")

    await handle_postcode_and_shipping(db, cart, postcode)
    await db.commit()
    await db.refresh(cart)

    return cart


import os

if os.getenv("SERVER_MODE") == "development":
    import debugpy

    debugpy.listen(("0.0.0.0", 5678))
    print("Debugger ready...")


@router.post("/add-to-cart")
async def add_to_cart_api(
    request: Request,
    response: Response,
    payload: AddToCartRequest,
    db: AsyncSession = Depends(get_db),
    user: dict | None = Depends(get_current_user),
):
    request_id = str(uuid.uuid4())[:6]
    current_user_id = user.get("user_id") if user else None
    session_cookie = request.cookies.get("cart_session")

    # merge before add if login just happened
    if current_user_id and session_cookie:
        await merge_guest_cart(db, session_cookie, current_user_id)
        response.delete_cookie("cart_session")

    if not current_user_id:
        session_token = get_or_create_session_token(request, response)
        user_id_for_cart = None
    else:
        session_token = None
        user_id_for_cart = current_user_id

    cart = None

    # Loop through each item and add it
    for item in payload.items:
        cart = await add_item_to_cart_variant(
            db,
            product_id=item.product_id,
            quantity=item.quantity,
            user_id=user_id_for_cart,
            session_token=session_token,
            variant_id=item.variant_id,
        )

    await handle_postcode_and_shipping(db, cart, payload.postcode)
    await db.commit()
    await db.refresh(cart)

    return {
        "cart_id": cart.id,
        "total_price": float(cart.total_price),
        "shipping": float(cart.shipping),
        "items_count": len(cart.items),
        "has_promotions": cart.has_promotions,
        "has_coupon": cart.has_coupon,
    }


@router.delete("/remove-from-cart")
async def remove_from_cart_api(
    request: Request,
    response: Response,
    product_id: str,
    quantity: int = 1,
    db: AsyncSession = Depends(get_db),
    user: dict | None = Depends(get_current_user),
    postcode: str | None = Query(None),
    variant_id: str | None = None,
):
    # Determine user identity
    current_user_id = None
    if user and user.get("user_id"):
        current_user_id = user["user_id"]

    # Handle user vs. guest cart
    session_token = None

    if not current_user_id:
        session_token = get_or_create_session_token(request, response)
        user_id_for_cart = None
    else:
        user_id_for_cart = current_user_id

    if not user_id_for_cart and not session_token:
        raise HTTPException(
            status_code=400, detail="Provide either user_id or session_token"
        )

    if user_id_for_cart is not None:
        query = select(Cart).where(Cart.user_id == user_id_for_cart)
    else:
        query = select(Cart).where(Cart.session_token == session_token)

    result = await db.execute(query)
    cart = result.scalars().first()

    if not cart:
        raise HTTPException(status_code=404, detail="Cart not found")

    if variant_id:
        item_query = select(CartItem).where(
            CartItem.cart_id == cart.id,
            CartItem.product_id == product_id,
            CartItem.variant_id == variant_id,
        )
    else:
        item_query = select(CartItem).where(
            CartItem.cart_id == cart.id,
            CartItem.product_id == product_id,
        )

    item_result = await db.execute(item_query)
    cart_item = item_result.scalars().first()

    if not cart_item:
        raise HTTPException(status_code=404, detail="Product not found in cart")

    # Remove item
    await db.delete(cart_item)

    await handle_postcode_and_shipping(db, cart, postcode)
    await db.commit()
    await db.refresh(cart)

    return {
        "message": "Item removed from cart",
        "total_price": float(cart.total_price),
        "items_remaining": len(cart.items),
    }


@router.get("/check-delivery", response_model=DeliveryResponse)
async def check_delivery(pincode: str):
    """Check available delivery options based on pincode."""

    if not pincode.isdigit() or len(pincode) != 6:
        raise HTTPException(status_code=400, detail="Invalid pincode format")

    serviceable_pincodes = {
        "110001": {
            "city": "Delhi",
            "options": [("Standard", 3, 50), ("Express", 1, 100)],
        },
        "400001": {
            "city": "Mumbai",
            "options": [("Standard", 4, 60), ("Express", 2, 120)],
        },
        "560001": {"city": "Bangalore", "options": [("Standard", 2, 40)]},
    }

    if pincode not in serviceable_pincodes:
        return DeliveryResponse(
            pincode=pincode,
            deliverable=False,
            options=[],
        )

    data = serviceable_pincodes[pincode]
    options = [
        DeliveryOption(
            type=name, estimated_days=days, cost=Decimal(str(cost)), available=True
        )
        for name, days, cost in data["options"]
    ]

    return DeliveryResponse(pincode=pincode, deliverable=True, options=options)


@router.put("/update-cart")
async def update_cart_api(
    request: Request,
    response: Response,
    product_id: str,
    quantity: int,
    db: AsyncSession = Depends(get_db),
    user: dict | None = Depends(get_current_user),
    postcode: str | None = Query(None),
    variant_id: str | None = None,
):
    """
    Update the exact quantity of a product in the cart.

    - If product not in cart → adds it with given quantity
    - If product in cart → updates quantity
    - If quantity = 0 → removes product from cart
    """
    if quantity < 0:
        raise HTTPException(status_code=400, detail="Quantity cannot be negative")

    # Determine user identity
    current_user_id = None
    if user and user.get("user_id"):
        current_user_id = user["user_id"]

    # Handle guest vs user cart
    session_token = None
    if not current_user_id:
        session_token = get_or_create_session_token(request, response)
        user_id_for_cart = None
    else:
        user_id_for_cart = current_user_id

    # Get current cart
    cart = await get_cart(db, user_id_for_cart, session_token=session_token)
    if not cart:
        cart = await create_cart(
            db, user_id=user_id_for_cart, session_token=session_token
        )

    # Check if product exists in cart
    existing_item = find_cart_item(cart, product_id, variant_id)

    if quantity == 0:
        # Remove if exists
        if existing_item:
            await remove_item_from_cart(
                db,
                product_id,
                user_id=user_id_for_cart,
                session_token=session_token,
                quantity=existing_item.quantity,
                variant_id=variant_id,
            )
    else:
        # Add or update quantity
        delta = quantity
        if existing_item:
            # Calculate delta to adjust to new quantity
            delta = quantity - existing_item.quantity

        # Only call add_item if there's a change
        if delta != 0:
            await add_item_to_cart_variant(
                db,
                product_id,
                delta,
                user_id=user_id_for_cart,
                session_token=session_token,
                variant_id=variant_id,
            )

    # Get updated cart
    updated_cart = await get_cart(db, user_id_for_cart, session_token=session_token)

    await handle_postcode_and_shipping(db, updated_cart, postcode)
    await db.commit()
    await db.refresh(updated_cart)

    return {
        "cart_id": updated_cart.id,
        "total_price": float(updated_cart.total_price),
        "items": [
            {
                "product_id": i.product_id,
                "variant_id": i.variant_id,
                "quantity": i.quantity,
                "unit_price": float(i.unit_price),
                "discounted_price": float(i.discounted_unit_price),
                "promotion_applied": i.applied_promotion_name,
            }
            for i in updated_cart.items
        ],
        "discount_summary": {
            "has_promotions": updated_cart.has_promotions,
            "has_coupon": updated_cart.has_coupon,
            "items_discount": float(updated_cart.items_discount),
            "coupon_discount": float(updated_cart.coupon_discount),
        },
    }


@router.delete("/clear-cart")
async def clear_cart_api(
    cart_id: str,
    db: AsyncSession = Depends(get_db),
):
    # Fetch cart
    query = select(Cart).where(Cart.id == cart_id)
    result = await db.execute(query)
    cart = result.scalar_one_or_none()

    if not cart:
        raise HTTPException(status_code=404, detail="Cart not found")

    # Delete all cart items belonging to this cart
    delete_query = (
        delete(CartItem)
        .where(CartItem.cart_id == cart_id)
        .execution_options(synchronize_session="fetch")
    )
    await db.execute(delete_query)

    # Reset all totals
    cart.items_total = 0.0
    cart.items_discount = 0.0
    cart.subtotal = 0.0
    cart.coupon_discount = 0.0
    cart.total_price = 0.0
    cart.has_promotions = False
    cart.has_coupon = False
    cart.applied_coupon_code = None
    cart.shipping = Decimal("0.00")

    await db.commit()
    await db.refresh(cart)

    return {
        "message": "Cart cleared successfully",
        "cart_id": cart_id,
        "total_price": float(cart.total_price),
    }


@router.post("/apply-coupon")
async def apply_coupon_to_cart(
    request: Request,
    response: Response,
    payload: CouponApplyRequest,
    db: AsyncSession = Depends(get_db),
    user: dict | None = Depends(get_current_user),
):
    """Apply a coupon to the cart"""
    # Determine user identity
    current_user_id = None
    if user and user.get("user_id"):
        current_user_id = user["user_id"]

    # Handle guest vs user cart
    session_token = None
    if not current_user_id:
        session_token = get_or_create_session_token(request, response)
        user_id_for_cart = None
    else:
        user_id_for_cart = current_user_id

    # Get cart
    cart = await get_cart(db, user_id_for_cart, session_token=session_token)
    if not cart:
        raise HTTPException(status_code=404, detail="Cart not found")

    # Check if cart already has promotions
    if cart.has_promotions:
        raise HTTPException(
            status_code=400,
            detail="Cannot apply coupon. Cart already has item promotions applied",
        )

    # Check if cart already has a coupon
    if cart.has_coupon:
        raise HTTPException(status_code=400, detail="Cart already has a coupon applied")

    # Apply coupon using discount service
    discount_service = DiscountService(db)
    result = await discount_service.apply_coupon_to_cart(cart, payload.coupon_code)

    if not result.get("success", False):
        raise HTTPException(status_code=400, detail=result.get("message"))

    await db.commit()
    await db.refresh(cart)

    return {
        "success": True,
        "message": "Coupon applied successfully",
        "discount_amount": float(result["discount_amount"]),
        "new_total": float(cart.total_price),
        "coupon_details": result.get("coupon_details"),
        "cart_summary": {
            "items_total": float(cart.items_total),
            "items_discount": float(cart.items_discount),
            "subtotal": float(cart.subtotal),
            "coupon_discount": float(cart.coupon_discount),
            "shipping": float(cart.shipping),
            "tax": float(cart.tax),
            "total_price": float(cart.total_price),
        },
    }


@router.delete("/remove-coupon")
async def remove_coupon_from_cart(
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
    user: dict | None = Depends(get_current_user),
):
    """Remove applied coupon from cart"""
    # Determine user identity
    current_user_id = None
    if user and user.get("user_id"):
        current_user_id = user["user_id"]

    # Handle guest vs user cart
    session_token = None
    if not current_user_id:
        session_token = get_or_create_session_token(request, response)
        user_id_for_cart = None
    else:
        user_id_for_cart = current_user_id

    # Get cart
    cart = await get_cart(db, user_id_for_cart, session_token=session_token)
    if not cart:
        raise HTTPException(status_code=404, detail="Cart not found")

    # Check if cart has a coupon
    if not cart.has_coupon:
        raise HTTPException(status_code=400, detail="No coupon applied to cart")

    # Remove coupon using discount service
    discount_service = DiscountService(db)
    result = await discount_service.remove_coupon_from_cart(cart)

    if not result.get("success", False):
        raise HTTPException(status_code=400, detail=result.get("message"))

    await db.commit()
    await db.refresh(cart)

    return {
        "success": True,
        "message": "Coupon removed successfully",
        "new_total": float(cart.total_price),
        "cart_summary": {
            "items_total": float(cart.items_total),
            "items_discount": float(cart.items_discount),
            "subtotal": float(cart.subtotal),
            "coupon_discount": float(cart.coupon_discount),
            "shipping": float(cart.shipping),
            "tax": float(cart.tax),
            "total_price": float(cart.total_price),
        },
    }


@router.get("/cart-summary")
async def get_cart_summary(
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: dict | None = Depends(get_current_user),
):
    """Get detailed cart summary with discounts breakdown"""
    # Determine user identity
    current_user_id = None
    if user and user.get("user_id"):
        current_user_id = user["user_id"]

    # Handle guest vs user cart
    session_token = None
    if not current_user_id:
        session_token = request.cookies.get("cart_session")
        user_id_for_cart = None
    else:
        user_id_for_cart = current_user_id

    # Get cart
    cart = await get_cart(db, user_id_for_cart, session_token=session_token)
    if not cart:
        raise HTTPException(status_code=404, detail="Cart not found")

    # Ensure promotions are applied
    discount_service = DiscountService(db)
    await discount_service.apply_promotions_to_cart(cart)
    await db.commit()
    await db.refresh(cart)

    # Calculate item-level discounts breakdown
    item_discounts = []
    total_item_discount = 0.0

    for item in cart.items:
        if not getattr(item, "is_active", True):
            continue

        item_discount = float(item.discount_per_unit) * item.quantity
        total_item_discount += item_discount

        item_discounts.append(
            {
                "product_id": item.product_id,
                "product_name": item.product_name,
                "variant_id": item.variant_id,
                "quantity": item.quantity,
                "unit_price": float(item.unit_price),
                "discount_per_unit": float(item.discount_per_unit),
                "discounted_unit_price": float(item.discounted_unit_price),
                "total_discount": item_discount,
                "final_price": float(item.final_price),
                "promotion_applied": (
                    item.applied_promotion_name if item.applied_promotion_id else None
                ),
                "promotion_id": item.applied_promotion_id,
            }
        )

    # Calculate savings
    total_savings = total_item_discount + float(cart.coupon_discount)
    original_total = float(cart.items_total) + float(cart.shipping) + float(cart.tax)

    return {
        "cart_id": cart.id,
        "user_id": cart.user_id,
        "session_token": cart.session_token,
        "summary": {
            "items_count": len([i for i in cart.items if i.is_active]),
            "items_total": float(cart.items_total),
            "items_discount": float(cart.items_discount),
            "subtotal": float(cart.subtotal),
            "coupon_discount": float(cart.coupon_discount),
            "shipping": float(cart.shipping),
            "tax": float(cart.tax),
            "total_price": float(cart.total_price),
            "original_total": original_total,
            "total_savings": total_savings,
            "savings_percentage": (
                round((total_savings / original_total * 100), 2)
                if original_total > 0
                else 0
            ),
        },
        "discount_breakdown": {
            "item_discounts": item_discounts,
            "total_item_discount": total_item_discount,
            "coupon_applied": cart.applied_coupon_code if cart.has_coupon else None,
            "coupon_discount": float(cart.coupon_discount),
        },
        "discount_status": {
            "has_promotions": cart.has_promotions,
            "has_coupon": cart.has_coupon,
            "discount_conflict": cart.has_promotions and cart.has_coupon,
            "can_apply_coupon": not cart.has_promotions and not cart.has_coupon,
            "can_apply_promotions": not cart.has_coupon,
        },
        "items": [
            {
                "id": item.id,
                "product_id": item.product_id,
                "variant_id": item.variant_id,
                "product_name": item.product_name,
                "quantity": item.quantity,
                "unit_price": float(item.unit_price),
                "discounted_unit_price": float(item.discounted_unit_price),
                "final_price": float(item.final_price),
                "promotion_applied": item.applied_promotion_name,
                "images": item.images,
                "variant_attributes": item.variant_attributes,
            }
            for item in cart.items
        ],
    }


@router.get("/validate-discounts")
async def validate_cart_discounts(
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: dict | None = Depends(get_current_user),
):
    """Validate and reapply all discounts to cart"""
    # Determine user identity
    current_user_id = None
    if user and user.get("user_id"):
        current_user_id = user["user_id"]

    # Handle guest vs user cart
    session_token = None
    if not current_user_id:
        session_token = request.cookies.get("cart_session")
        user_id_for_cart = None
    else:
        user_id_for_cart = current_user_id

    # Get cart
    cart = await get_cart(db, user_id_for_cart, session_token=session_token)
    if not cart:
        raise HTTPException(status_code=404, detail="Cart not found")

    # Reapply all promotions
    discount_service = DiscountService(db)
    promotion_result = await discount_service.apply_promotions_to_cart(cart)

    # Revalidate coupon if applied
    coupon_valid = True
    coupon_message = None

    if cart.has_coupon and cart.applied_coupon_code:
        # Revalidate coupon
        from schemas.order_coupon import CouponValidationRequest

        # Calculate cart subtotal for validation
        cart_subtotal = float(cart.subtotal)
        product_ids = [item.product_id for item in cart.items]

        validation_payload = CouponValidationRequest(
            coupon_code=cart.applied_coupon_code,
            cart_total=cart_subtotal,
            product_ids=product_ids,
            category_ids=[],  # You may need to fetch category_ids
        )
        # Import the validation function
        from apis.v1.order_coupon import validate_coupon

        validation_result = await validate_coupon(validation_payload, db)

        if not validation_result.is_valid:
            # Remove invalid coupon
            await discount_service.remove_coupon_from_cart(cart)
            coupon_valid = False
            coupon_message = validation_result.message

    # Recalculate totals
    await discount_service.recalculate_cart_totals(cart)
    await db.commit()
    await db.refresh(cart)

    return {
        "success": True,
        "message": "Discounts validated and reapplied",
        "promotions_applied": promotion_result["has_promotions"],
        "coupon_valid": coupon_valid,
        "coupon_message": coupon_message,
        "cart_summary": {
            "items_total": float(cart.items_total),
            "items_discount": float(cart.items_discount),
            "subtotal": float(cart.subtotal),
            "coupon_discount": float(cart.coupon_discount),
            "total_price": float(cart.total_price),
        },
    }
