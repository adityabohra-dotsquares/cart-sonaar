from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from deps import get_db

from service.admin.promotion_admin_service import get_promotion_summary, get_promotion_performance
from schemas.admin.promotion_admin import PromotionSummaryResponse, PromotionPerformanceResponse

router = APIRouter()


@router.get("/summary", response_model=PromotionSummaryResponse)
async def admin_promotion_summary(
    db: AsyncSession = Depends(get_db),
):
    return await get_promotion_summary(db)


@router.get("/{promotion_id}/performance", response_model=PromotionPerformanceResponse)
async def admin_promotion_performance(
    promotion_id: str,
    db: AsyncSession = Depends(get_db),
):
    return await get_promotion_performance(db, promotion_id)