from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from deps import get_db
from schemas.admin.tax_admin import (
    TaxSummaryResponse,
    TaxRuleListResponse,
    TaxDetailResponse,
)

from service.admin.tax_admin_service import (
    get_tax_summary,
    search_tax_rules,
    get_tax_detail,
)

router = APIRouter()


# ==========================================
# TAX SUMMARY
# ==========================================
@router.get("/summary", response_model=TaxSummaryResponse)
async def admin_tax_summary(
    db: AsyncSession = Depends(get_db),
):
    return await get_tax_summary(db)


# ==========================================
# TAX RULE EXPLORER
# ==========================================
@router.get("/rules", response_model=TaxRuleListResponse)
async def admin_tax_rules(
    tax_id: str | None = Query(None),
    country: str | None = Query(None),
    state: str | None = Query(None),
    product_id: str | None = Query(None),
    category_id: str | None = Query(None),
    brand_id: str | None = Query(None),
    is_active: bool | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    return await search_tax_rules(
        db=db,
        tax_id=tax_id,
        country=country,
        state=state,
        product_id=product_id,
        category_id=category_id,
        brand_id=brand_id,
        is_active=is_active,
    )


# ==========================================
# TAX DETAIL
# ==========================================
@router.get("/{tax_id}", response_model=TaxDetailResponse)
async def admin_tax_detail(
    tax_id: str,
    db: AsyncSession = Depends(get_db),
):
    return await get_tax_detail(db, tax_id)
