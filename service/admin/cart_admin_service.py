import os
from dotenv import load_dotenv
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, distinct, and_, exists, case
from models.cart import Cart, CartItem
from utils.query_builder import parse_date, add_condition
from datetime import datetime, timezone, timedelta
from models.applied_discount import AppliedDiscount
from models.coupon_usage import CouponUsage

load_dotenv()


HIGH_VALUE_THRESHOLD = float(
    os.getenv("ADMIN_HIGH_VALUE_CART_THRESHOLD", "500")
)

async def get_cart_summary(db: AsyncSession):
    """
    Returns admin cart dashboard summary
    """

    # TOTAL CARTS (with items)
    total_carts_query = select(func.count(distinct(Cart.id))).join(Cart.items)
    total_carts = (await db.execute(total_carts_query)).scalar() or 0

    # USER VS GUEST
    user_carts_query = (
        select(func.count(distinct(Cart.id)))
        .where(Cart.user_id.isnot(None))
        .join(Cart.items)
    )
    user_carts = (await db.execute(user_carts_query)).scalar() or 0

    guest_carts_query = (
        select(func.count(distinct(Cart.id)))
        .where(Cart.user_id.is_(None))
        .join(Cart.items)
    )
    guest_carts = (await db.execute(guest_carts_query)).scalar() or 0

    # COUPONS & PROMOTIONS
    coupon_query = (
        select(func.count(distinct(Cart.id)))
        .where(Cart.has_coupon.is_(True))
        .join(Cart.items)
    )
    carts_with_coupon = (await db.execute(coupon_query)).scalar() or 0

    promo_query = (
        select(func.count(distinct(Cart.id)))
        .where(Cart.has_promotions.is_(True))
        .join(Cart.items)
    )
    carts_with_promotions = (await db.execute(promo_query)).scalar() or 0

    # TOTAL VALUE & AVG VALUE
    cart_subq = (
        select(Cart.id, Cart.total_price)
        .join(Cart.items)
        .distinct()
        .subquery()
    )

    value_query = select(
        func.coalesce(func.sum(cart_subq.c.total_price), 0),
        func.coalesce(func.avg(cart_subq.c.total_price), 0),
    )

    total_value, avg_value = (await db.execute(value_query)).first()


    # HIGH VALUE CARTS
    high_value_query = (
        select(func.count(distinct(Cart.id)))
        .where(Cart.total_price >= HIGH_VALUE_THRESHOLD)
        .join(Cart.items)
    )
    high_value_carts = (await db.execute(high_value_query)).scalar() or 0

    # SHIPPING ISSUES
    shipping_issue_query = (
        select(func.count(distinct(Cart.id)))
        .join(Cart.items)
        .where(CartItem.is_shippable.is_(False))
    )
    carts_with_shipping_issues = (
        await db.execute(shipping_issue_query)
    ).scalar() or 0

    return {
        "total_carts": total_carts,
        "user_carts": user_carts,
        "guest_carts": guest_carts,
        "carts_with_coupon": carts_with_coupon,
        "carts_with_promotions": carts_with_promotions,
        "total_cart_value": float(total_value or 0),
        "average_cart_value": float(avg_value or 0),
        "high_value_carts": high_value_carts,
        "carts_with_shipping_issues": carts_with_shipping_issues,
    }


async def search_carts(db: AsyncSession, filters):
    # sanitize pagination & limits
    filters.normalize()
    conditions = []

    # BASIC FILTERS
    basic_filters = [
        (filters.user_id, Cart.user_id, "eq"),
        (filters.session_token, Cart.session_token, "eq"),
        (filters.has_coupon, Cart.has_coupon, "eq"),
        (filters.has_promotions, Cart.has_promotions, "eq"),
        (filters.postcode, Cart.postcode, "eq"),
        (filters.min_total, Cart.total_price, "gte"),
        (filters.max_total, Cart.total_price, "lte"),
    ]

    for value, column, op in basic_filters:
        add_condition(conditions, value, column, op)

    # DATE FILTERS
    created_from = parse_date(filters.created_from)
    created_to = parse_date(filters.created_to)
    updated_from = parse_date(filters.updated_from)
    updated_to = parse_date(filters.updated_to)

    date_filters = [
        (created_from, Cart.created_at, "gte"),
        (created_to, Cart.created_at, "lte"),
        (updated_from, Cart.updated_at, "gte"),
        (updated_to, Cart.updated_at, "lte"),
    ]

    for value, column, op in date_filters:
        add_condition(conditions, value, column, op)

    # SHIPPING FAILURE FILTER
    shipping_fail_exists = exists(
        select(1).where(
            and_(
                CartItem.cart_id == Cart.id,
                CartItem.is_shippable.is_(False),
            )
        )
    )

    if filters.shipping_failed is True:
        conditions.append(shipping_fail_exists)
    elif filters.shipping_failed is False:
        conditions.append(~shipping_fail_exists)

    # ITEM COUNT SUBQUERY
    item_count_subq = (
        select(
            CartItem.cart_id.label("cart_id"),
            func.coalesce(func.sum(CartItem.quantity), 0).label("total_items"),
        )
        .group_by(CartItem.cart_id)
        .subquery()
    )

    # MAIN QUERY
    query = (
        select(
            Cart.id,
            Cart.user_id,
            Cart.session_token,
            Cart.total_price,
            Cart.items_total,
            Cart.shipping,
            Cart.tax,
            Cart.has_coupon,
            Cart.has_promotions,
            Cart.postcode,
            Cart.created_at,
            Cart.updated_at,
            func.coalesce(item_count_subq.c.total_items, 0).label("total_items"),
            case((shipping_fail_exists, True), else_=False).label("shipping_failed"),
        )
        .outerjoin(item_count_subq, item_count_subq.c.cart_id == Cart.id)
        .where(*conditions)
        .order_by(Cart.updated_at.desc())
    )

    # COUNT QUERY
    count_query = select(func.count()).select_from(
        select(Cart.id).where(*conditions).subquery()
    )
    total = (await db.execute(count_query)).scalar() or 0

    # PAGINATION
    offset = (filters.page - 1) * filters.limit
    result = await db.execute(query.offset(offset).limit(filters.limit))
    rows = result.all()

    carts = [
        {
            "id": r.id,
            "user_id": r.user_id,
            "session_token": r.session_token,
            "total_price": float(r.total_price or 0),
            "items_total": float(r.items_total or 0),
            "shipping": float(r.shipping or 0),
            "tax": float(r.tax or 0),
            "has_coupon": r.has_coupon,
            "has_promotions": r.has_promotions,
            "postcode": r.postcode,
            "total_items": int(r.total_items or 0),
            "shipping_failed": r.shipping_failed,
            "created_at": r.created_at,
            "updated_at": r.updated_at,
        }
        for r in rows
    ]

    return {
        "total": total,
        "page": filters.page,
        "limit": filters.limit,
        "carts": carts,
    }


async def get_abandoned_carts(db: AsyncSession, minutes: int = 60):

    if minutes < 1:
        minutes = 60

    cutoff_time = datetime.utcnow() - timedelta(minutes=minutes)

    # ITEM COUNT SUBQUERY
    item_count_subq = (
        select(
            CartItem.cart_id.label("cart_id"),
            func.coalesce(func.sum(CartItem.quantity), 0).label("total_items"),
        )
        .group_by(CartItem.cart_id)
        .subquery()
    )

    # MAIN QUERY
    query = (
        select(
            Cart.id,
            Cart.user_id,
            Cart.session_token,
            Cart.total_price,
            Cart.has_coupon,
            Cart.has_promotions,
            Cart.postcode,
            Cart.created_at,
            Cart.updated_at,
            func.coalesce(item_count_subq.c.total_items, 0).label("total_items"),
        )
        .join(item_count_subq, item_count_subq.c.cart_id == Cart.id)
        .where(
            Cart.updated_at < cutoff_time,   # inactive
            item_count_subq.c.total_items > 0  # has items
        )
        .order_by(Cart.updated_at.asc())  # oldest first
    )

    result = await db.execute(query)
    rows = result.all()

    carts = []
    now = datetime.now(timezone.utc)

    for r in rows:
        inactive_minutes = int((now - r.updated_at).total_seconds() / 60)

        carts.append({
            "id": r.id,
            "user_id": r.user_id,
            "session_token": r.session_token,
            "total_price": float(r.total_price or 0),
            "total_items": int(r.total_items or 0),
            "has_coupon": r.has_coupon,
            "has_promotions": r.has_promotions,
            "postcode": r.postcode,
            "minutes_inactive": inactive_minutes,
            "created_at": r.created_at,
            "updated_at": r.updated_at,
        })

    return {
        "total": len(carts),
        "threshold_minutes": minutes,
        "carts": carts,
    }


async def get_cart_detail(db: AsyncSession, cart_id: str):
    
    # CART
    cart = await db.get(Cart, cart_id)

    if not cart:
        raise HTTPException(status_code=404, detail="Cart not found")

    # ITEMS
    items_query = select(CartItem).where(CartItem.cart_id == cart_id)
    items = (await db.execute(items_query)).scalars().all()

    item_list = []
    for i in items:
        item_list.append({
            "id": i.id,
            "product_id": i.product_id,
            "variant_id": i.variant_id,
            "product_name": i.product_name,
            "quantity": i.quantity,
            "unit_price": float(i.unit_price or 0),
            "original_price": float(i.original_price or 0),
            "final_price": float(i.final_price or 0),
            "promotion_name": i.applied_promotion_name,
            "promotion_discount": float(i.promotion_discount or 0),
            "is_shippable": i.is_shippable,
            "is_active": i.is_active,
        })

    # APPLIED DISCOUNTS
    discount_query = select(AppliedDiscount).where(
        AppliedDiscount.cart_id == cart_id,
        AppliedDiscount.is_active.is_(True)
    )

    discount_rows = (await db.execute(discount_query)).scalars().all()

    discount_list = []
    for d in discount_rows:
        discount_list.append({
            "id": d.id,
            "applied_on": d.applied_on.value if d.applied_on else None,
            "discount_type": d.discount_type.value if d.discount_type else None,
            "discount_value": float(d.discount_value or 0),
            "discount_amount": float(d.discount_amount or 0),
            "original_price": float(d.original_price or 0),
            "discounted_price": float(d.discounted_price or 0),
            "coupon_code": d.coupon_code,
            "promotion_id": d.promotion_id,
            "coupon_id": d.coupon_id,
            "applied_at": d.applied_at,
        })

    # RESPONSE
    return {
        "id": cart.id,
        "user_id": cart.user_id,
        "session_token": cart.session_token,
        "items_total": float(cart.items_total or 0),
        "items_discount": float(cart.items_discount or 0),
        "coupon_discount": float(cart.coupon_discount or 0),
        "shipping": float(cart.shipping or 0),
        "tax": float(cart.tax or 0),
        "total_price": float(cart.total_price or 0),
        "has_coupon": cart.has_coupon,
        "has_promotions": cart.has_promotions,
        "applied_coupon_code": cart.applied_coupon_code,
        "created_at": cart.created_at,
        "updated_at": cart.updated_at,
        "items": item_list,
        "applied_discounts": discount_list,
    }

async def get_live_discount_carts(db: AsyncSession):
    """
    All carts currently holding active discounts
    """

    # =============================
    # carts with any discount
    # =============================
    query = (
        select(
            Cart.id,
            Cart.user_id,
            Cart.session_token,
            Cart.total_price,
            Cart.items_total,
            Cart.items_discount,
            Cart.coupon_discount,
            Cart.created_at,
            Cart.updated_at,
            func.coalesce(func.sum(CartItem.quantity), 0).label("total_items"),
        )
        .join(CartItem, CartItem.cart_id == Cart.id)
        .where(
            (Cart.has_coupon.is_(True)) |
            (Cart.has_promotions.is_(True))
        )
        .group_by(Cart.id)
        .order_by(Cart.updated_at.desc())
    )

    rows = (await db.execute(query)).all()

    carts = []
    total_discount_locked = 0.0
    total_cart_value_locked = 0.0

    for r in rows:
        coupon_discount = float(r.coupon_discount or 0)
        promo_discount = float(r.items_discount or 0)
        total_discount = coupon_discount + promo_discount

        cart_total = float(r.items_total or 0)
        final_total = float(r.total_price or 0)

        total_discount_locked += total_discount
        total_cart_value_locked += final_total

        carts.append({
            "cart_id": r.id,
            "user_id": r.user_id,
            "session_token": r.session_token,
            "cart_total": cart_total,
            "total_discount": total_discount,
            "coupon_discount": coupon_discount,
            "promotion_discount": promo_discount,
            "final_total": final_total,
            "total_items": int(r.total_items or 0),
            "created_at": r.created_at,
            "updated_at": r.updated_at,
        })

    return {
        "total_carts": len(carts),
        "total_discount_locked": total_discount_locked,
        "total_cart_value_locked": total_cart_value_locked,
        "carts": carts,
    }

