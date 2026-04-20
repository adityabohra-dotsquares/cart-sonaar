from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession
from deps import get_db

from schemas.admin.wishlist_admin import (
    WishlistSummaryResponse,
    WishlistListResponse,
)

from service.admin.wishlist_admin_service import (
    get_wishlist_summary,
    search_wishlists,
)

router = APIRouter()


# SUMMARY
@router.get("/summary", response_model=WishlistSummaryResponse)
async def admin_wishlist_summary(
    db: AsyncSession = Depends(get_db),
):
    return await get_wishlist_summary(db)


# SEARCH / EXPLORER
@router.get("", response_model=WishlistListResponse)
async def admin_search_wishlist(
    user_id: str | None = Query(None),
    session_id: str | None = Query(None),
    product_id: str | None = Query(None),
    only_active: bool | None = Query(None),
    page: int = Query(1),
    limit: int = Query(20),
    db: AsyncSession = Depends(get_db),
):
    return await search_wishlists(
        db=db,
        user_id=user_id,
        session_id=session_id,
        product_id=product_id,
        only_active=only_active,
        page=page,
        limit=limit,
    )
