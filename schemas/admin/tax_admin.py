from pydantic import BaseModel
from typing import List, Optional
from datetime import datetime


# ===============================
# SUMMARY
# ===============================
class TaxSummaryResponse(BaseModel):
    total_taxes: int
    active_taxes: int
    inactive_taxes: int

    total_rules: int
    active_rules: int
    inactive_rules: int

    countries_covered: int
    states_covered: int


# ===============================
# TAX RULE ITEM
# ===============================
class TaxRuleItem(BaseModel):
    id: str
    tax_id: str
    tax_name: str
    rate: float

    country: Optional[str]
    state: Optional[str]

    category_id: Optional[str]
    product_identifier: Optional[str]
    brand_id: Optional[str]

    is_active: bool
    created_at: Optional[datetime]
    updated_at: Optional[datetime]


class TaxRuleListResponse(BaseModel):
    total: int
    rules: List[TaxRuleItem]


# ===============================
# SINGLE TAX DETAIL
# ===============================
class TaxDetailRule(BaseModel):
    id: str
    country: Optional[str]
    state: Optional[str]

    category_id: Optional[str]
    product_identifier: Optional[str]
    brand_id: Optional[str]

    is_active: bool
    created_at: Optional[datetime]
    updated_at: Optional[datetime]


class TaxDetailResponse(BaseModel):
    id: str
    name: str
    rate: float
    is_active: bool

    created_at: Optional[datetime]
    updated_at: Optional[datetime]

    total_rules: int
    active_rules: int

    rules: List[TaxDetailRule]
