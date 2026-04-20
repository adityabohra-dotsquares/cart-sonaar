from datetime import datetime, timezone
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from models.applied_discount import AppliedDiscount
from models.item_promotion import ItemPromotion


async def get_discount_financial_summary(db: AsyncSession):
    now = datetime.now(timezone.utc)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)

    # =====================================
    # TOTAL DISCOUNT EVER GIVEN
    # =====================================
    total_discount_query = select(
        func.coalesce(func.sum(AppliedDiscount.discount_amount), 0)
    ).where(AppliedDiscount.is_active.is_(True))

    total_discount_given = float((await db.execute(total_discount_query)).scalar() or 0)

    # =====================================
    # TODAY DISCOUNT
    # =====================================
    today_discount_query = select(
        func.coalesce(func.sum(AppliedDiscount.discount_amount), 0)
    ).where(
        AppliedDiscount.is_active.is_(True),
        AppliedDiscount.applied_at >= today_start
    )

    today_discount_given = float((await db.execute(today_discount_query)).scalar() or 0)

    # =====================================
    # AVG PER USE
    # =====================================
    total_uses_query = select(func.count(AppliedDiscount.id)).where(
        AppliedDiscount.is_active.is_(True)
    )

    total_uses = (await db.execute(total_uses_query)).scalar() or 0

    avg_discount_per_use = 0.0
    if total_uses > 0:
        avg_discount_per_use = total_discount_given / total_uses

    # =====================================
    # AVG PER CART
    # =====================================
    cart_avg_query = select(
        func.count(func.distinct(AppliedDiscount.cart_id))
    ).where(AppliedDiscount.is_active.is_(True))

    total_carts = (await db.execute(cart_avg_query)).scalar() or 0

    avg_discount_per_cart = 0.0
    if total_carts > 0:
        avg_discount_per_cart = total_discount_given / total_carts

    # =====================================
    # COUPON VS PROMOTION SPLIT
    # =====================================
    coupon_discount_query = select(
        func.coalesce(func.sum(AppliedDiscount.discount_amount), 0)
    ).where(
        AppliedDiscount.coupon_id.is_not(None),
        AppliedDiscount.is_active.is_(True)
    )

    coupon_discount_total = float((await db.execute(coupon_discount_query)).scalar() or 0)

    promo_discount_query = select(
        func.coalesce(func.sum(AppliedDiscount.discount_amount), 0)
    ).where(
        AppliedDiscount.promotion_id.is_not(None),
        AppliedDiscount.is_active.is_(True)
    )

    promotion_discount_total = float((await db.execute(promo_discount_query)).scalar() or 0)

    # =====================================
    # TOP COUPONS BY DISCOUNT
    # =====================================
    top_coupon_query = (
        select(
            AppliedDiscount.coupon_code,
            func.coalesce(func.sum(AppliedDiscount.discount_amount), 0).label("total")
        )
        .where(AppliedDiscount.coupon_code.is_not(None))
        .group_by(AppliedDiscount.coupon_code)
        .order_by(func.sum(AppliedDiscount.discount_amount).desc())
        .limit(5)
    )

    coupon_rows = (await db.execute(top_coupon_query)).all()

    top_coupon_discounts = [
        {
            "coupon_code": r.coupon_code,
            "total_discount": float(r.total or 0)
        }
        for r in coupon_rows
    ]

    # =====================================
    # TOP PROMOTIONS BY DISCOUNT
    # =====================================
    top_promo_query = (
        select(
            AppliedDiscount.promotion_id,
            func.coalesce(func.sum(AppliedDiscount.discount_amount), 0).label("total")
        )
        .where(AppliedDiscount.promotion_id.is_not(None))
        .group_by(AppliedDiscount.promotion_id)
        .order_by(func.sum(AppliedDiscount.discount_amount).desc())
        .limit(5)
    )

    promo_rows = (await db.execute(top_promo_query)).all()

    # get promo names
    promo_map_query = select(ItemPromotion.id, ItemPromotion.name)
    promo_map_rows = (await db.execute(promo_map_query)).all()
    promo_map = {p.id: p.name for p in promo_map_rows}

    top_promotion_discounts = [
        {
            "promotion_id": r.promotion_id,
            "promotion_name": promo_map.get(r.promotion_id, "Unknown"),
            "total_discount": float(r.total or 0)
        }
        for r in promo_rows
    ]

    return {
        "total_discount_given": total_discount_given,
        "today_discount_given": today_discount_given,
        "avg_discount_per_use": avg_discount_per_use,
        "avg_discount_per_cart": avg_discount_per_cart,
        "coupon_discount_total": coupon_discount_total,
        "promotion_discount_total": promotion_discount_total,
        "top_coupon_discounts": top_coupon_discounts,
        "top_promotion_discounts": top_promotion_discounts,
    }
