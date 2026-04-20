from fastapi import APIRouter, Depends
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from deps import get_db
from schemas.admin.coupon_admin import (
    CouponSummaryResponse,
    CouponReservationResponse,
    CouponHealthResponse,
    UserDiscountSummaryResponse
    )

from service.admin.coupon_admin_service import (
    get_coupon_summary,
    get_active_coupon_reservations,
    get_user_discount_history,
    get_coupon_health
    )


router = APIRouter()


@router.get("/summary", response_model=CouponSummaryResponse)
async def admin_coupon_summary(
    db: AsyncSession = Depends(get_db),
):
    return await get_coupon_summary(db)
 

@router.get("/reservations", response_model=CouponReservationResponse)
async def admin_coupon_reservations(
    db: AsyncSession = Depends(get_db),
):
    return await get_active_coupon_reservations(db)


@router.get("/health", response_model=CouponHealthResponse)
async def admin_coupon_health(
    coupon_code: str | None = Query(None),
    coupon_id: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    return await get_coupon_health(db, coupon_code, coupon_id)


@router.get("/user-history", response_model=UserDiscountSummaryResponse)
async def admin_user_discount_history(
    user_id: str | None = Query(None),
    session_token: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    return await get_user_discount_history(db, user_id, session_token)
