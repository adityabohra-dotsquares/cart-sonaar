from datetime import datetime, timezone
from fastapi import HTTPException
from sqlalchemy import select, func, case
from sqlalchemy.ext.asyncio import AsyncSession

from models.item_promotion import ItemPromotion
from models.promotion_usage import PromotionUsage
from models.applied_discount import AppliedDiscount, DiscountAppliedOn


async def get_promotion_summary(db: AsyncSession):
    now = datetime.now(timezone.utc)

    # =========================================
    # PROMOTION CONFIG COUNTS
    # =========================================
    promo_stats_query = select(
        func.count(ItemPromotion.id).label("total"),
        func.count(case((ItemPromotion.is_active.is_(True), 1))).label("active"),
        func.count(case((ItemPromotion.is_active.is_(False), 1))).label("inactive"),
        func.count(case((ItemPromotion.end_date < now, 1))).label("expired"),
    )

    promo_stats = (await db.execute(promo_stats_query)).first()

    total_promotions = promo_stats.total or 0
    active_promotions = promo_stats.active or 0
    inactive_promotions = promo_stats.inactive or 0
    expired_promotions = promo_stats.expired or 0

    # =========================================
    # USAGE STATS
    # =========================================
    usage_query = select(
        func.count(PromotionUsage.id).label("total"),
        func.count(case((PromotionUsage.is_active.is_(True), 1))).label("active"),
        func.count(case((PromotionUsage.order_id.is_not(None), 1))).label("converted"),
    )

    usage = (await db.execute(usage_query)).first()

    total_usage = usage.total or 0
    active_usage = usage.active or 0
    converted_usage = usage.converted or 0

    # =========================================
    # TOTAL DISCOUNT GIVEN
    # (from AppliedDiscount table)
    # =========================================
    discount_query = select(
        func.coalesce(func.sum(AppliedDiscount.discount_amount), 0)
    ).where(
        AppliedDiscount.promotion_id.is_not(None),
        AppliedDiscount.is_active.is_(True)
    )

    total_discount_given = float((await db.execute(discount_query)).scalar() or 0)

    avg_discount_per_use = 0.0
    if total_usage > 0:
        avg_discount_per_use = total_discount_given / total_usage

    # =========================================
    # TOP USED PROMOTIONS
    # =========================================
    top_used_query = (
        select(
            PromotionUsage.promotion_id,
            PromotionUsage.promotion_name,
            func.count(PromotionUsage.id).label("count")
        )
        .group_by(PromotionUsage.promotion_id, PromotionUsage.promotion_name)
        .order_by(func.count(PromotionUsage.id).desc())
        .limit(5)
    )

    top_used_rows = (await db.execute(top_used_query)).all()
    top_used = [
        {
            "promotion_id": r.promotion_id,
            "promotion_name": r.promotion_name,
            "count": r.count
        }
        for r in top_used_rows
    ]

    # =========================================
    # TOP DISCOUNT BURNING PROMOTIONS
    # =========================================
    top_discount_query = (
        select(
            AppliedDiscount.promotion_id,
            func.coalesce(func.sum(AppliedDiscount.discount_amount), 0).label("total_discount")
        )
        .where(AppliedDiscount.promotion_id.is_not(None))
        .group_by(AppliedDiscount.promotion_id)
        .order_by(func.sum(AppliedDiscount.discount_amount).desc())
        .limit(5)
    )

    discount_rows = (await db.execute(top_discount_query)).all()

    # Need promotion names
    promo_map_query = select(ItemPromotion.id, ItemPromotion.name)
    promo_map_rows = (await db.execute(promo_map_query)).all()
    promo_map = {p.id: p.name for p in promo_map_rows}

    top_discounted = [
        {
            "promotion_id": r.promotion_id,
            "promotion_name": promo_map.get(r.promotion_id, "Unknown"),
            "total_discount": float(r.total_discount or 0)
        }
        for r in discount_rows
    ]

    return {
        "total_promotions": total_promotions,
        "active_promotions": active_promotions,
        "inactive_promotions": inactive_promotions,
        "expired_promotions": expired_promotions,
        "total_usage": total_usage,
        "active_usage": active_usage,
        "converted_usage": converted_usage,
        "total_discount_given": total_discount_given,
        "avg_discount_per_use": avg_discount_per_use,
        "top_used_promotions": top_used,
        "top_discounted_promotions": top_discounted,
    }

async def get_promotion_performance(
    db: AsyncSession,
    promotion_id: str,
):
    # ===============================
    # FETCH PROMOTION
    # ===============================
    promotion = await db.get(ItemPromotion, promotion_id)

    if not promotion:
        raise HTTPException(status_code=404, detail="Promotion not found")

    # ===============================
    # USAGE STATS
    # ===============================
    usage_query = select(
        func.count(PromotionUsage.id).label("total"),
        func.count(case((PromotionUsage.is_active.is_(True), 1))).label("active"),
        func.count(case((PromotionUsage.order_id.is_not(None), 1))).label("converted"),
    ).where(PromotionUsage.promotion_id == promotion_id)

    usage = (await db.execute(usage_query)).first()

    total_usage = usage.total or 0
    active_in_carts = usage.active or 0
    converted = usage.converted or 0

    # ===============================
    # DISCOUNT GIVEN
    # ===============================
    discount_query = select(
        func.coalesce(func.sum(AppliedDiscount.discount_amount), 0)
    ).where(
        AppliedDiscount.promotion_id == promotion_id,
        AppliedDiscount.is_active.is_(True)
    )

    total_discount = float((await db.execute(discount_query)).scalar() or 0)

    avg_discount = 0.0
    if total_usage > 0:
        avg_discount = total_discount / total_usage

    # ===============================
    # TOP PRODUCTS USING PROMO
    # ===============================
    top_products_query = (
        select(
            PromotionUsage.product_id,
            func.count(PromotionUsage.id).label("count")
        )
        .where(PromotionUsage.promotion_id == promotion_id)
        .group_by(PromotionUsage.product_id)
        .order_by(func.count(PromotionUsage.id).desc())
        .limit(5)
    )

    rows = (await db.execute(top_products_query)).all()

    top_products = [
        {
            "product_id": r.product_id,
            "usage_count": r.count
        }
        for r in rows
    ]

    return {
        "promotion_id": promotion.id,
        "promotion_name": promotion.name,
        "is_active": promotion.is_active,
        "total_usage": total_usage,
        "active_in_carts": active_in_carts,
        "converted_to_orders": converted,
        "total_discount_given": total_discount,
        "avg_discount_per_use": avg_discount,
        "top_products": top_products,
    }