from fastapi import HTTPException
from sqlalchemy import select, func, case, or_
from sqlalchemy.ext.asyncio import AsyncSession
from datetime import datetime, timezone

from models.order_coupon import OrderCoupon
from models.coupon_usage import CouponUsage, CouponUsageStatus
from models.applied_discount import AppliedDiscount
from models.promotion_usage import PromotionUsage
from models.cart import Cart


async def get_coupon_summary(db: AsyncSession):
    now = datetime.now(timezone.utc)

    # COUPON CONFIG COUNTS (single query)
    coupon_stats_query = select(
        func.count(OrderCoupon.id).label("total"),
        func.count(case((OrderCoupon.is_active.is_(True), 1))).label("active"),
        func.count(case((OrderCoupon.is_active.is_(False), 1))).label("inactive"),
        func.count(case((OrderCoupon.end_date < now, 1))).label("expired"),
    )

    coupon_stats = (await db.execute(coupon_stats_query)).first()

    total_coupons = coupon_stats.total or 0
    active_coupons = coupon_stats.active or 0
    inactive_coupons = coupon_stats.inactive or 0
    expired_coupons = coupon_stats.expired or 0

    lifecycle_query = select(
        func.count(case((CouponUsage.status == CouponUsageStatus.RESERVED, 1))).label("reserved"),
        func.count(case((CouponUsage.status == CouponUsageStatus.APPLIED, 1))).label("applied"),
        func.count(case((CouponUsage.status == CouponUsageStatus.USED, 1))).label("used"),
        func.count(case((CouponUsage.status == CouponUsageStatus.CANCELLED, 1))).label("cancelled"),
        func.count(case((CouponUsage.status == CouponUsageStatus.EXPIRED, 1))).label("expired"),
    )

    lifecycle = (await db.execute(lifecycle_query)).first()

    total_reserved = lifecycle.reserved or 0
    total_applied = lifecycle.applied or 0
    total_used = lifecycle.used or 0
    total_cancelled = lifecycle.cancelled or 0
    total_expired = lifecycle.expired or 0

    active_reservations = (await db.execute(
        select(func.count(CouponUsage.id)).where(
            CouponUsage.status == CouponUsageStatus.RESERVED,
            case(
                (CouponUsage.reserved_until.is_(None), True),
                else_=CouponUsage.reserved_until > now
            )
        )
    )).scalar() or 0


    expired_reservations = (await db.execute(
        select(func.count(CouponUsage.id)).where(
            CouponUsage.status == CouponUsageStatus.RESERVED,
            CouponUsage.reserved_until.is_not(None),
            CouponUsage.reserved_until < now
        )
    )).scalar() or 0


    top_used_query = (
        select(
            CouponUsage.coupon_code,
            func.count(CouponUsage.id).label("count")
        )
        .where(CouponUsage.status == CouponUsageStatus.USED)
        .group_by(CouponUsage.coupon_code)
        .order_by(func.count(CouponUsage.id).desc())
        .limit(5)
    )

    top_used_rows = (await db.execute(top_used_query)).all()
    top_used = [{"coupon_code": r.coupon_code, "count": r.count} for r in top_used_rows]

    # TOP RESERVED COUPONS
    top_reserved_query = (
        select(
            CouponUsage.coupon_code,
            func.count(CouponUsage.id).label("count")
        )
        .where(CouponUsage.status == CouponUsageStatus.RESERVED)
        .group_by(CouponUsage.coupon_code)
        .order_by(func.count(CouponUsage.id).desc())
        .limit(5)
    )

    top_reserved_rows = (await db.execute(top_reserved_query)).all()
    top_reserved = [{"coupon_code": r.coupon_code, "count": r.count} for r in top_reserved_rows]

    return {
        "total_coupons": total_coupons,
        "active_coupons": active_coupons,
        "inactive_coupons": inactive_coupons,
        "expired_coupons": expired_coupons,
        "total_reserved": total_reserved,
        "total_applied": total_applied,
        "total_used": total_used,
        "total_cancelled": total_cancelled,
        "total_expired": total_expired,
        "active_reservations": active_reservations,
        "expired_reservations": expired_reservations,
        "top_used_coupons": top_used,
        "top_reserved_coupons": top_reserved,
    }

async def get_active_coupon_reservations(db: AsyncSession):
    now = datetime.utcnow()

    query = (
        select(
            CouponUsage.coupon_code,
            CouponUsage.user_id,    
            CouponUsage.cart_id,
            CouponUsage.reserved_at,
            CouponUsage.reserved_until,
            Cart.total_price,
        )
        .join(Cart, Cart.id == CouponUsage.cart_id, isouter=True)
        .where(CouponUsage.status == CouponUsageStatus.RESERVED)
        .order_by(
            CouponUsage.reserved_at.is_(None),
            CouponUsage.reserved_at.asc()
        )

    )

    result = await db.execute(query)
    rows = result.all()

    reservations = []

    for r in rows:
        minutes_reserved = 0
        if r.reserved_at:
            minutes_reserved = int((now - r.reserved_at).total_seconds() / 60)

        expired = False
        state = "active"

        if r.reserved_until and r.reserved_until < now:
            expired = True
            state = "stale"  # expired but not cleaned yet

        cart_total = float(r.total_price) if r.total_price is not None else 0.0

        reservations.append({
            "coupon_code": r.coupon_code,
            "user_id": r.user_id,
            "cart_id": r.cart_id,
            "reserved_at": r.reserved_at,
            "reserved_until": r.reserved_until,
            "minutes_reserved": minutes_reserved,
            "is_expired": expired,
            "reservation_state": state,
            "cart_total": cart_total
        })

    return {
        "total": len(reservations),
        "reservations": reservations,
    }



async def get_coupon_health(
    db: AsyncSession,
    coupon_code: str | None,
    coupon_id: str | None,
):
    if not coupon_code and not coupon_id:
        raise HTTPException(status_code=400, detail="Provide coupon_code or coupon_id")

    now = datetime.now(timezone.utc)


    # FETCH COUPON

    if coupon_id:
        coupon = await db.get(OrderCoupon, coupon_id)
    else:
        query = select(OrderCoupon).where(OrderCoupon.code == coupon_code)
        coupon = (await db.execute(query)).scalars().first()

    if not coupon:
        raise HTTPException(status_code=404, detail="Coupon not found")


    # USAGE COUNTS

    usage_query = select(
        func.count(case((CouponUsage.status == CouponUsageStatus.RESERVED, 1))).label("reserved"),
        func.count(case((CouponUsage.status == CouponUsageStatus.APPLIED, 1))).label("applied"),
        func.count(case((CouponUsage.status == CouponUsageStatus.USED, 1))).label("used"),
        func.count(case((CouponUsage.status == CouponUsageStatus.CANCELLED, 1))).label("cancelled"),
        func.count(case((CouponUsage.status == CouponUsageStatus.EXPIRED, 1))).label("expired"),
    ).where(CouponUsage.coupon_id == coupon.id)

    usage = (await db.execute(usage_query)).first()

    total_reserved = usage.reserved or 0
    total_applied = usage.applied or 0
    total_used = usage.used or 0
    total_cancelled = usage.cancelled or 0
    total_expired = usage.expired or 0


    # CURRENTLY RESERVED (active only)

    currently_reserved = (await db.execute(
        select(func.count(CouponUsage.id)).where(
            CouponUsage.coupon_id == coupon.id,
            CouponUsage.status == CouponUsageStatus.RESERVED,
            case(
                (CouponUsage.reserved_until.is_(None), True),
                else_=CouponUsage.reserved_until > now
            )
        )
    )).scalar() or 0


    # ACTIVE IN CARTS

    active_in_carts = currently_reserved  # reserved == active in cart


    # CONVERSION RATE

    conversion_rate = 0.0
    if total_reserved > 0:
        conversion_rate = round(total_used / total_reserved, 4)


    # TOTAL DISCOUNT GIVEN

    discount_query = select(
        func.coalesce(func.sum(AppliedDiscount.discount_amount), 0)
    ).where(AppliedDiscount.coupon_id == coupon.id)

    total_discount_given = float((await db.execute(discount_query)).scalar() or 0)


    # REMAINING USES

    remaining = None
    if coupon.usage_limit:
        remaining = coupon.usage_limit - (coupon.times_used + coupon.current_reservations)
        remaining = max(0, remaining)

    return {
        "coupon_id": coupon.id,
        "coupon_code": coupon.code,
        "name": coupon.name,
        "is_active": coupon.is_active,
        "start_date": coupon.start_date,
        "end_date": coupon.end_date,
        "usage_limit": coupon.usage_limit,
        "per_user_limit": coupon.per_user_limit,
        "remaining_uses": remaining,
        "total_reserved": total_reserved,
        "total_applied": total_applied,
        "total_used": total_used,
        "total_cancelled": total_cancelled,
        "total_expired": total_expired,
        "currently_reserved": currently_reserved,
        "active_in_carts": active_in_carts,
        "conversion_rate": conversion_rate,
        "total_discount_given": total_discount_given,
    }


async def get_user_discount_history(
    db: AsyncSession,
    user_id: str | None,
    session_token: str | None,
):
    if not user_id and not session_token:
        raise HTTPException(
            status_code=400,
            detail="Provide user_id or session_token"
        )

    now = datetime.now(timezone.utc)


    # COUPON HISTORY

    coupon_query = select(CouponUsage)

    if user_id:
        coupon_query = coupon_query.where(CouponUsage.user_id == user_id)
    elif session_token:
        coupon_query = coupon_query.join(Cart, Cart.id == CouponUsage.cart_id).where(
            Cart.session_token == session_token
        )

    coupon_rows = (await db.execute(coupon_query)).scalars().all()

    coupons = []
    active_reserved = 0

    for c in coupon_rows:
        expired = False
        if c.reserved_until and c.reserved_until < now:
            expired = True

        if c.status == CouponUsageStatus.RESERVED and not expired:
            active_reserved += 1

        coupons.append({
            "coupon_code": c.coupon_code,
            "status": c.status.value if c.status else None,
            "cart_id": c.cart_id,
            "reserved_at": c.reserved_at,
            "used_at": c.used_at,
            "expired": expired
        })


    # PROMOTION HISTORY

    promo_query = select(PromotionUsage)

    if user_id:
        promo_query = promo_query.where(PromotionUsage.user_id == user_id)
    elif session_token:
        promo_query = promo_query.join(Cart, Cart.id == PromotionUsage.cart_id).where(
            Cart.session_token == session_token
        )

    promo_rows = (await db.execute(promo_query)).scalars().all()

    promotions = []
    for p in promo_rows:
        promotions.append({
            "promotion_id": p.promotion_id,
            "promotion_name": p.promotion_name,
            "product_id": p.product_id,
            "cart_id": p.cart_id,
            "order_id": p.order_id,
            "applied_at": p.applied_at
        })


    # TOTAL DISCOUNT RECEIVED

    total_discount_query = select(
        func.coalesce(func.sum(AppliedDiscount.discount_amount), 0)
    )

    if user_id:
        total_discount_query = total_discount_query.where(
            AppliedDiscount.cart.has(user_id=user_id)
        )
    elif session_token:
        total_discount_query = total_discount_query.join(Cart).where(
            Cart.session_token == session_token
        )

    total_discount_received = float(
        (await db.execute(total_discount_query)).scalar() or 0
    )


    # COUPON DISCOUNT TOTAL

    coupon_discount_query = select(
        func.coalesce(func.sum(AppliedDiscount.discount_amount), 0)
    ).where(AppliedDiscount.coupon_id.is_not(None))

    if user_id:
        coupon_discount_query = coupon_discount_query.where(
            AppliedDiscount.cart.has(user_id=user_id)
        )
    elif session_token:
        coupon_discount_query = coupon_discount_query.join(Cart).where(
            Cart.session_token == session_token
        )

    total_coupon_discount = float(
        (await db.execute(coupon_discount_query)).scalar() or 0
    )


    # PROMOTION DISCOUNT TOTAL

    promo_discount_query = select(
        func.coalesce(func.sum(AppliedDiscount.discount_amount), 0)
    ).where(AppliedDiscount.promotion_id.is_not(None))

    if user_id:
        promo_discount_query = promo_discount_query.where(
            AppliedDiscount.cart.has(user_id=user_id)
        )
    elif session_token:
        promo_discount_query = promo_discount_query.join(Cart).where(
            Cart.session_token == session_token
        )

    total_promotion_discount = float(
        (await db.execute(promo_discount_query)).scalar() or 0
    )


    # ACTIVE CART DISCOUNT

    active_discount_query = select(
        func.coalesce(func.sum(AppliedDiscount.discount_amount), 0)
    ).where(AppliedDiscount.is_active.is_(True))

    if user_id:
        active_discount_query = active_discount_query.where(
            AppliedDiscount.cart.has(user_id=user_id)
        )
    elif session_token:
        active_discount_query = active_discount_query.join(Cart).where(
            Cart.session_token == session_token
        )

    active_cart_discount = float(
        (await db.execute(active_discount_query)).scalar() or 0
    )

    return {
        "user_id": user_id,
        "session_token": session_token,
        "total_discount_received": total_discount_received,
        "total_coupon_discount": total_coupon_discount,
        "total_promotion_discount": total_promotion_discount,
        "active_cart_discount": active_cart_discount,
        "active_reserved_coupons": active_reserved,
        "coupons": coupons,
        "promotions": promotions,
    }
