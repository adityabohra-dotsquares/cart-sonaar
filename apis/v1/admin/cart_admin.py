from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession
from deps import get_db
from service.admin.cart_admin_service import (
    get_abandoned_carts, 
    get_cart_detail,
    get_cart_summary,
    search_carts,
    get_live_discount_carts
)
from schemas.admin.cart_admin import (
    AdminCartSummaryResponse,
    AdminCartListResponse,
    AdminCartSearchFilters,
    AdminCartDetailResponse,
    AdminAbandonedCartResponse,
    AdminLiveDiscountCartResponse
)

router = APIRouter()


# SUMMARY API
@router.get("/summary", response_model=AdminCartSummaryResponse)
async def admin_cart_summary(
    db: AsyncSession = Depends(get_db),
):
    return await get_cart_summary(db)


# SEARCH + FILTER API
@router.get("", response_model=AdminCartListResponse)
async def admin_search_carts(
    filters: AdminCartSearchFilters = Depends(),
    db: AsyncSession = Depends(get_db),
):
    return await search_carts(db=db, filters=filters)


@router.get("/abandoned", response_model=AdminAbandonedCartResponse)
async def admin_abandoned_carts(
    minutes: int = Query(60, description="Inactive threshold in minutes"),
    db: AsyncSession = Depends(get_db),
):
    return await get_abandoned_carts(db=db, minutes=minutes)


@router.get("/{cart_id}", response_model=AdminCartDetailResponse)
async def admin_cart_detail(
    cart_id: str,
    db: AsyncSession = Depends(get_db),
):
    return await get_cart_detail(db, cart_id)


@router.get("/discounts/live", response_model=AdminLiveDiscountCartResponse)
async def admin_live_discount_carts(
    db: AsyncSession = Depends(get_db),
):
    return await get_live_discount_carts(db)