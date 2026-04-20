# shopper-beats-cart/service/cart.py
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload
from sqlalchemy import text
from models.cart import Cart, CartItem
from utils.product_client import get_product_info
from fastapi import Response, HTTPException
import uuid
from utils.tax_rules import get_applicable_taxes, calculate_cart_tax
from service.discount_service import DiscountService 
from decimal import Decimal

# ---------------------------
# Cart Getters / Creators
# ---------------------------
def select_images(product_data: dict, variant_data: dict | None = None):
    """
    Returns the best image list:
    - If variant has images → return variant.images
    - Else return product.images
    """
    if variant_data:
        v_images = variant_data.get("images") or []
        if v_images:
            return v_images

    return product_data.get("images") or []


async def get_cart_with_time(
    db: AsyncSession,
    user_id: str = None,
    session_token: str = None,
    sort_dir: str = "desc",
):
    query = (
        select(Cart)
        .options(
            selectinload(Cart.items),
            selectinload(Cart.applied_discounts),
        )
    )

    if user_id:
        query = query.filter(Cart.user_id == user_id)
    elif session_token:
        query = query.filter(Cart.session_token == session_token)
    else:
        return None

    # sorting
    created_col = Cart.created_at
    if sort_dir == "asc":
        query = query.order_by(created_col.asc())
    else:
        query = query.order_by(created_col.desc())

    result = await db.execute(query)
    cart = result.scalars().first()
    if not cart:
        return None

    # Apply promotions if not already applied
    discount_service = DiscountService(db)
    await discount_service.apply_promotions_to_cart(cart)

    # 🔹 TAX ADDITION STARTS HERE
    # taxes = await get_applicable_taxes(
    #     db=db,
    #     country="",
    #     state="",
    # )
    taxes=0.0
    cart_data = cart.__dict__

    # only active items for tax calculation
    active_items = [i for i in cart.items if getattr(i, "is_active", True)]

    tax_data = calculate_cart_tax(active_items, taxes)

    cart_data.update(tax_data)

    return cart


async def get_cart(db: AsyncSession, user_id: str = None, session_token: str = None):
    """Fetch a cart with items eagerly loaded."""
    query = (
        select(Cart)
        .options(
            selectinload(Cart.items),
            selectinload(Cart.applied_discounts),
        )
    )
    if user_id:
        query = query.filter(Cart.user_id == user_id)
    elif session_token:
        query = query.filter(Cart.session_token == session_token)
    else:
        return None

    result = await db.execute(query)
    return result.scalars().first()


async def create_cart(
    db: AsyncSession, user_id: str | None = None, session_token: str = None
):
    validate_cart_identity(user_id, session_token)
    cart = Cart(user_id=user_id, session_token=session_token)
    db.add(cart)
    await db.commit()
    await db.refresh(cart)
    return cart


# ---------------------------
# Cart Item Operations (UPDATED with Discounts)
# ---------------------------


async def add_item_to_cart_variant(
    db: AsyncSession,
    product_id: str,
    quantity: int,
    user_id: str | None,
    session_token: str | None,
    variant_id: str | None = None,
):
    cart = await get_cart(db, user_id=user_id, session_token=session_token)
    if not cart:
        cart = await create_cart(db, user_id=user_id, session_token=session_token)

    product_data = await get_product_info(product_id)
    if not product_data:
        raise HTTPException(status_code=404, detail="Product not found")
    
    variants = product_data.get("variants") or []
    base_title = product_data["title"]
    
    # ---- snapshot from product ----
    product_sku = product_data.get("sku")
    product_unique_code = product_data.get("unique_code")
    handling_time_days = product_data.get("handling_time_days")
    product_ean_code = product_data.get("ean_code")
    product_ships_from_location = product_data.get("ships_from_location")

    # prices
    selling_price = Decimal(product_data.get("price")) if product_data.get("price") else Decimal("0")
    rrp_price = Decimal(product_data.get("rrp_price")) if product_data.get("rrp_price") else Decimal("0")
    cost_price = Decimal(product_data.get("cost_price")) if product_data.get("cost_price") else Decimal("0")
    
    variant_data = None
    variant_attributes: list[dict] = []

    # ---------------- VARIANT LOGIC ----------------
    if variants:
        if not variant_id:
            raise HTTPException(status_code=400, detail="Variant selection required.")

        variant_data = next((v for v in variants if v["id"] == variant_id), None)
        if not variant_data:
            raise HTTPException(status_code=404, detail="Invalid variant.")

        unit_selling_price = float(variant_data.get("price", selling_price))
        variant_rrp = float(variant_data.get("rrp_price", rrp_price))
        variant_cost = float(variant_data.get("cost_price", cost_price))
        
        unit_price = Decimal(str(unit_selling_price))
        unit_rrp = Decimal(str(variant_rrp)) if variant_rrp > 0 else Decimal(str(rrp_price))
        unit_cost = Decimal(str(variant_cost)) if variant_cost > 0 else Decimal(str(cost_price))
        
        available_stock = int(variant_data.get("stock", 0))

        attrs = variant_data.get("attributes") or []
        variant_attributes = [{"name": a["name"], "value": a["value"]} for a in attrs]

        variant_sku = variant_data.get("sku")
        variant_unique_code = variant_data.get("unique_code")
        variant_ean_code = variant_data.get("ean_code")
        variant_ships_from_location = variant_data.get("ships_from_location")

        if variant_data.get("handling_time_days") is not None:
            handling_time_days = variant_data.get("handling_time_days")

        if attrs:
            attrs_str = ", ".join(f"{a['name']}: {a['value']}" for a in attrs)
            product_name = f"{base_title} ({attrs_str})"
        else:
            product_name = base_title

    # ---------------- SIMPLE PRODUCT ----------------
    else:
        variant_id = None
        
        unit_price = Decimal(str(selling_price))
        unit_rrp = Decimal(str(rrp_price)) if rrp_price > 0 else Decimal("0.00")
        unit_cost = Decimal(str(cost_price)) if cost_price > 0 else Decimal("0.00")
        
        available_stock = int(product_data.get("stock", 0))
        product_name = base_title
        variant_attributes = []

        variant_sku = product_sku
        variant_unique_code = product_unique_code
        variant_ean_code = product_ean_code
        variant_ships_from_location = product_ships_from_location

    # ---- FINAL SNAPSHOT VALUES ----
    final_sku = variant_sku or product_sku
    final_unique_code = variant_unique_code or product_unique_code
    final_ean_code = variant_ean_code or product_ean_code
    final_ships_from_location = variant_ships_from_location or product_ships_from_location

    # images snapshot
    images = select_images(product_data, variant_data)
    
    # tags snapshot
    tags = product_data.get("tags") or []
    
    # existing item?
    existing_item = next(
        (i for i in cart.items if i.product_id == product_id and i.variant_id == variant_id),
        None,
    )

    current_qty = existing_item.quantity if existing_item else 0
    new_total_qty = current_qty + quantity

    # ---------- STOCK CHECK ----------
    if available_stock <= 0:
        raise HTTPException(status_code=400, detail="This product is currently out of stock.")

    if new_total_qty > available_stock:
        remaining = max(available_stock - current_qty, 0)

        if remaining <= 0:
            raise HTTPException(
                status_code=400,
                detail=f"Only {available_stock} items available in stock.",
            )
        else:
            raise HTTPException(
                status_code=400,
                detail=f"You can only add {remaining} more of this item.",
            )

    # ---------------- UPDATE EXISTING ----------------
    if existing_item:
        existing_item.quantity = new_total_qty
        existing_item.unit_price = unit_price
        existing_item.original_price = unit_price * new_total_qty
        
        existing_item.rrp_price_snapshot = unit_rrp
        existing_item.cost_price_snapshot = unit_cost
        
        existing_item.product_name = product_name
        existing_item.images = images
        existing_item.tags = tags
        existing_item.variant_attributes = variant_attributes

        # SNAPSHOT FIELDS
        existing_item.sku = final_sku
        existing_item.unique_code = final_unique_code
        existing_item.vendor_id = product_data.get("vendor_id")
        existing_item.ean_code = final_ean_code
        existing_item.ships_from_location = final_ships_from_location

        existing_item.handling_time_days = handling_time_days
        existing_item.available_stock = available_stock

    # ---------------- CREATE NEW ----------------
    else:
        item = CartItem(
            cart_id=cart.id,
            product_id=product_id,
            variant_id=variant_id,
            quantity=quantity,
            unit_price=unit_price,
            original_price=unit_price * quantity,
            rrp_price_snapshot=unit_rrp,
            cost_price_snapshot=unit_cost,
            product_name=product_name,
            images=images,
            tags=tags,
            variant_attributes=variant_attributes,

            # SNAPSHOT FIELDS
            sku=final_sku,
            unique_code=final_unique_code,
            vendor_id=product_data.get("vendor_id"),
            ean_code=final_ean_code,
            ships_from_location=final_ships_from_location,

            handling_time_days=handling_time_days,
            available_stock=available_stock,
        )
        db.add(item)
        cart.items.append(item)

    # -------- PROMOTIONS --------
    discount_service = DiscountService(db)
    if existing_item:
        await discount_service.apply_promotion_to_cart_item(existing_item, product_data)
    else:
        await db.flush()
        await discount_service.apply_promotion_to_cart_item(item, product_data)

    await discount_service.recalculate_cart_totals(cart)
    await db.commit()
    await db.refresh(cart)
    
    return cart


async def update_cart_total(db: AsyncSession, cart: Cart):
    """Recalculate total and commit changes."""
    discount_service = DiscountService(db)
    await discount_service.recalculate_cart_totals(cart)
    await db.commit()
    await db.refresh(cart)
    return cart


# ---------------------------
# Cart Merge / Identity
# ---------------------------


def validate_cart_identity(user_id: str | None, session_token: str | None):
    if (user_id and session_token) or (not user_id and not session_token):
        raise ValueError("Cart must have either user_id or session_token, not both.")


async def get_user_or_guest_cart(
    db: AsyncSession, user_id: str | None, session_token: str | None
):
    if user_id:
        return await get_cart(db, user_id=user_id)
    elif session_token:
        return await get_cart(db, session_token=session_token)
    else:
        raise ValueError("Must provide either user_id or session_token")


async def merge_guest_cart(db: AsyncSession, session_token: str, user_id: str):
    merge_id = str(uuid.uuid4())[:8]

    if not session_token:
        return await get_cart(db, user_id=user_id)

    # lock user cart row (prevents double merge race)
    await db.execute(
        text("SELECT id FROM carts WHERE user_id = :uid FOR UPDATE"),
        {"uid": user_id},
    )

    guest_cart = await get_cart(db, session_token=session_token)
    user_cart = await get_cart(db, user_id=user_id)

    if not guest_cart:
        return user_cart or await create_cart(db, user_id=user_id)

    if not user_cart:
        guest_cart.user_id = user_id
        guest_cart.session_token = None
        await db.commit()
        await db.refresh(guest_cart)
        return guest_cart

    discount_service = DiscountService(db)

    user_items_map = {
        (i.product_id, i.variant_id): i
        for i in user_cart.items
    }

    # move/merge items
    for item in guest_cart.items:
        key = (item.product_id, item.variant_id)
        existing = user_items_map.get(key)

        if existing:
            existing.quantity += item.quantity
        else:
            item.cart_id = user_cart.id
            user_cart.items.append(item)

    # recalc promotions
    await discount_service.recalculate_cart_totals(user_cart)

    # move applied discounts
    if hasattr(guest_cart, "applied_discounts") and guest_cart.applied_discounts:

        # ---- MOVE DISCOUNTS SAFELY ----
        guest_discounts = list(guest_cart.applied_discounts or [])

        if guest_discounts:

            for disc in guest_discounts:
                disc.cart = user_cart

            # critical: flush reassignment first
            await db.flush()

            # now detach discounts from guest cart relationship
            guest_cart.applied_discounts.clear()

            await db.flush()

        await db.flush()

    await db.delete(guest_cart)
    await db.commit()
    await db.refresh(user_cart)

    return user_cart


# ---------------------------
# Session Token Helpers
# ---------------------------


def get_or_create_session_token(request, response: Response):
    session_token = request.cookies.get("cart_session")
    if not session_token:
        session_token = str(uuid.uuid4())
        response.set_cookie(
            key="cart_session",
            value=session_token,
            httponly=True,
            samesite="Lax",
            max_age=60 * 60 * 24 * 7,  # 7 days
        )
    return session_token


def get_or_create_wishlist_token(request, response: Response):
    session_token = request.cookies.get("wishlist_session")
    if not session_token:
        session_token = str(uuid.uuid4())
        response.set_cookie(
            key="wishlist_session",
            value=session_token,
            httponly=True,
            samesite="Lax",
            max_age=60 * 60 * 24 * 7,  # 7 days
        )
    return session_token


def find_cart_item(cart, product_id: str, variant_id: str | None):
    """Finds a cart item matching product_id and optional variant_id."""
    return next(
        (
            item
            for item in cart.items
            if item.product_id == product_id
            and (
                (variant_id is None and item.variant_id is None)
                or (variant_id is not None and item.variant_id == variant_id)
            )
        ),
        None,
    )


async def remove_item_from_cart(
    db: AsyncSession,
    product_id: str,
    quantity: int,
    user_id: str | None,
    session_token: str | None,
    variant_id: str | None = None,
):
    """Remove or reduce quantity of an item from the user's or guest's cart."""
    cart = await get_cart(db, user_id=user_id, session_token=session_token)
    if not cart:
        raise HTTPException(status_code=404, detail="Cart not found")

    existing_item = find_cart_item(cart, product_id, variant_id)
    if not existing_item:
        raise HTTPException(status_code=404, detail="Item not found in cart")

    # Adjust quantity or remove item
    if existing_item.quantity > quantity:
        existing_item.quantity -= quantity
        # Re-apply promotion after quantity change
        product_data = await get_product_info(product_id)
        if product_data:
            discount_service = DiscountService(db)
            await discount_service.apply_promotion_to_cart_item(existing_item, product_data)
    else:
        await db.delete(existing_item)
        cart.items.remove(existing_item)

    # Recalculate totals
    discount_service = DiscountService(db)
    await discount_service.recalculate_cart_totals(cart)
    await db.commit()
    await db.refresh(cart, attribute_names=["items"])
    return cart


# ---------------------------
# New Discount-related Functions
# ---------------------------


async def apply_coupon_to_cart_service(
    db: AsyncSession,
    cart_id: str,
    coupon_code: str
):
    """Apply coupon to cart (service layer)"""
    result = await db.execute(
        select(Cart).where(Cart.id == cart_id).options(selectinload(Cart.items))
    )
    cart = result.scalar_one_or_none()
    
    if not cart:
        raise HTTPException(status_code=404, detail="Cart not found")
    
    discount_service = DiscountService(db)
    result = await discount_service.apply_coupon_to_cart(cart, coupon_code)
    
    if not result.get("success", False):
        raise HTTPException(status_code=400, detail=result.get("message"))
    
    await db.commit()
    await db.refresh(cart)
    
    return result


async def remove_coupon_from_cart_service(
    db: AsyncSession,
    cart_id: str
):
    """Remove coupon from cart (service layer)"""
    result = await db.execute(
        select(Cart).where(Cart.id == cart_id).options(selectinload(Cart.items))
    )
    cart = result.scalar_one_or_none()
    
    if not cart:
        raise HTTPException(status_code=404, detail="Cart not found")
    
    discount_service = DiscountService(db)
    result = await discount_service.remove_coupon_from_cart(cart)
    
    if not result.get("success", False):
        raise HTTPException(status_code=400, detail=result.get("message"))
    
    await db.commit()
    await db.refresh(cart)
    
    return result