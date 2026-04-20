from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from deps import get_db

from service.admin.discount_admin_service import get_discount_financial_summary
from schemas.admin.discount_admin import DiscountFinancialSummaryResponse

router = APIRouter()


@router.get("/financial-impact", response_model=DiscountFinancialSummaryResponse)
async def admin_discount_financial_summary(
    db: AsyncSession = Depends(get_db),
):
    return await get_discount_financial_summary(db)
