from schemas.tax_rules import (
    TaxUpsert,
    TaxRuleUpsert,
    PaginatedResponse,
    TaxOut,
    TaxRuleOut,
)
from models.tax_rules import Tax, TaxRule
from sqlalchemy.future import select
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from fastapi import Depends
from deps import get_db
from fastapi import Query
from sqlalchemy import func
from fastapi import APIRouter

router = APIRouter()


@router.post("/upsert-tax")
async def upsert_tax(
    payload: TaxUpsert,
    db: AsyncSession = Depends(get_db),
):
    if payload.id:
        tax = await db.get(Tax, payload.id)
        if not tax:
            raise HTTPException(404, "Tax not found")

        tax.name = payload.name
        tax.rate = payload.rate
        tax.is_active = payload.is_active
    else:
        tax = Tax(
            name=payload.name,
            rate=payload.rate,
            is_active=payload.is_active,
        )
        db.add(tax)

    await db.commit()
    await db.refresh(tax)
    return tax


@router.get(
    "/list-taxes",
    response_model=PaginatedResponse[TaxOut],
)
async def list_taxes(
    db: AsyncSession = Depends(get_db),
    page: int = Query(1, ge=1),
    size: int = Query(10, ge=1, le=100),
):
    offset = (page - 1) * size

    total = await db.scalar(select(func.count(Tax.id)))

    result = await db.execute(
        select(Tax).order_by(Tax.created_at.desc()).offset(offset).limit(size)
    )

    rows = result.scalars().all()

    return PaginatedResponse(
        total=total,
        page=page,
        limit=size,
        pages=(total + size - 1) // size,
        data=rows,
    )


@router.delete("/taxes/{tax_id}")
async def delete_tax(
    tax_id: str,
    db: AsyncSession = Depends(get_db),
):
    tax = await db.get(Tax, tax_id)
    if not tax:
        raise HTTPException(404, "Tax not found")

    tax.is_active = False
    await db.commit()
    return {"message": "Tax disabled"}


@router.post("/upsert-tax-rule")
async def upsert_tax_rule(
    payload: TaxRuleUpsert,
    db: AsyncSession = Depends(get_db),
):
    if payload.id:
        rule = await db.get(TaxRule, payload.id)
        if not rule:
            raise HTTPException(404, "Tax rule not found")
    else:
        rule = TaxRule()
        db.add(rule)

    rule.tax_id = payload.tax_id
    rule.country = payload.country
    rule.state = payload.state
    rule.category_id = payload.category_id
    rule.product_identifier = payload.product_identifier
    rule.brand_id = payload.brand_id
    rule.is_active = payload.is_active

    await db.commit()
    await db.refresh(rule)
    return rule


@router.get(
    "/list-tax-rules",
    response_model=PaginatedResponse[TaxRuleOut],
)
async def list_tax_rules(
    db: AsyncSession = Depends(get_db),
    page: int = Query(1, ge=1),
    size: int = Query(10, ge=1, le=100),
):
    offset = (page - 1) * size

    total = await db.scalar(select(func.count(TaxRule.id)))

    result = await db.execute(
        select(TaxRule).order_by(TaxRule.created_at.desc()).offset(offset).limit(size)
    )

    rows = result.scalars().all()

    return PaginatedResponse(
        total=total,
        page=page,
        limit=size,
        pages=(total + size - 1) // size,
        data=rows,
    )


@router.delete("/tax-rules/{rule_id}")
async def disable_tax_rule(
    rule_id: str,
    db: AsyncSession = Depends(get_db),
):
    rule = await db.get(TaxRule, rule_id)
    if not rule:
        raise HTTPException(404, "Tax rule not found")

    rule.is_active = False
    await db.commit()
    return {"message": "Tax rule disabled"}
