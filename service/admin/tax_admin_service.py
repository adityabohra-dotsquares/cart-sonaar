from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, case, distinct
from fastapi import HTTPException

from models.tax_rules import Tax, TaxRule


# =========================================================
# SUMMARY DASHBOARD
# =========================================================
async def get_tax_summary(db: AsyncSession):

    tax_stats_query = select(
        func.count(Tax.id),
        func.count(case((Tax.is_active.is_(True), 1))),
        func.count(case((Tax.is_active.is_(False), 1))),
    )

    total_taxes, active_taxes, inactive_taxes = (
        await db.execute(tax_stats_query)
    ).first()

    rule_stats_query = select(
        func.count(TaxRule.id),
        func.count(case((TaxRule.is_active.is_(True), 1))),
        func.count(case((TaxRule.is_active.is_(False), 1))),
    )

    total_rules, active_rules, inactive_rules = (
        await db.execute(rule_stats_query)
    ).first()

    country_count = (
        await db.execute(
            select(func.count(distinct(TaxRule.country))).where(TaxRule.country.is_not(None))
        )
    ).scalar() or 0

    state_count = (
        await db.execute(
            select(func.count(distinct(TaxRule.state))).where(TaxRule.state.is_not(None))
        )
    ).scalar() or 0

    return {
        "total_taxes": total_taxes or 0,
        "active_taxes": active_taxes or 0,
        "inactive_taxes": inactive_taxes or 0,
        "total_rules": total_rules or 0,
        "active_rules": active_rules or 0,
        "inactive_rules": inactive_rules or 0,
        "countries_covered": country_count,
        "states_covered": state_count,
    }


# =========================================================
# TAX RULE EXPLORER
# =========================================================
async def search_tax_rules(
    db: AsyncSession,
    tax_id: str | None = None,
    country: str | None = None,
    state: str | None = None,
    product_id: str | None = None,
    category_id: str | None = None,
    brand_id: str | None = None,
    is_active: bool | None = None,
):

    query = (
        select(
            TaxRule.id,
            TaxRule.tax_id,
            Tax.name,
            Tax.rate,
            TaxRule.country,
            TaxRule.state,
            TaxRule.category_id,
            TaxRule.product_identifier,
            TaxRule.brand_id,
            TaxRule.is_active,
            TaxRule.created_at,
            TaxRule.updated_at,
        )
        .join(Tax, Tax.id == TaxRule.tax_id)
    )

    conditions = []

    if tax_id:
        conditions.append(TaxRule.tax_id == tax_id)
    if country:
        conditions.append(TaxRule.country == country)
    if state:
        conditions.append(TaxRule.state == state)
    if product_id:
        conditions.append(TaxRule.product_identifier == product_id)
    if category_id:
        conditions.append(TaxRule.category_id == category_id)
    if brand_id:
        conditions.append(TaxRule.brand_id == brand_id)
    if is_active is not None:
        conditions.append(TaxRule.is_active.is_(is_active))

    if conditions:
        query = query.where(*conditions)

    result = await db.execute(query.order_by(TaxRule.created_at.desc()))
    rows = result.all()

    rules = [
        {
            "id": r.id,
            "tax_id": r.tax_id,
            "tax_name": r.name,
            "rate": float(r.rate),
            "country": r.country,
            "state": r.state,
            "category_id": r.category_id,
            "product_identifier": r.product_identifier,
            "brand_id": r.brand_id,
            "is_active": r.is_active,
            "created_at": r.created_at,
            "updated_at": r.updated_at,
        }
        for r in rows
    ]

    return {
        "total": len(rules),
        "rules": rules,
    }


# =========================================================
# SINGLE TAX DETAIL
# =========================================================
async def get_tax_detail(db: AsyncSession, tax_id: str):

    tax = await db.get(Tax, tax_id)
    if not tax:
        raise HTTPException(status_code=404, detail="Tax not found")

    rules_query = select(TaxRule).where(TaxRule.tax_id == tax_id)
    rule_rows = (await db.execute(rules_query)).scalars().all()

    active_rules = sum(1 for r in rule_rows if r.is_active)

    rules = [
        {
            "id": r.id,
            "country": r.country,
            "state": r.state,
            "category_id": r.category_id,
            "product_identifier": r.product_identifier,
            "brand_id": r.brand_id,
            "is_active": r.is_active,
            "created_at": r.created_at,
            "updated_at": r.updated_at,
        }
        for r in rule_rows
    ]

    return {
        "id": tax.id,
        "name": tax.name,
        "rate": float(tax.rate),
        "is_active": tax.is_active,
        "created_at": tax.created_at,
        "updated_at": tax.updated_at,
        "total_rules": len(rule_rows),
        "active_rules": active_rules,
        "rules": rules,
    }
