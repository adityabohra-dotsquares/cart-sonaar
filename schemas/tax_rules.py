from pydantic import BaseModel
from typing import Optional
from decimal import Decimal
from typing import Generic, List, TypeVar

T = TypeVar("T")


class PaginatedResponse(BaseModel, Generic[T]):
    total: int
    page: int
    limit: int
    pages: int
    data: List[T]


class TaxUpsert(BaseModel):
    id: Optional[str] = None  
    name: str
    rate: Decimal
    is_active: bool = True


class TaxRuleUpsert(BaseModel):
    id: Optional[str] = None
    tax_id: str

    country: Optional[str] = None
    state: Optional[str] = None

    category_id: Optional[str] = None
    product_identifier: Optional[str] = None
    brand_id: Optional[str] = None

    is_active: bool = True


class TaxRuleOut(BaseModel):
    id: str
    tax_id: str
    country: str | None
    state: str | None
    category_id: str | None
    product_identifier: str | None
    brand_id: str | None
    is_active: bool

    class Config:
        from_attributes = True


class TaxOut(BaseModel):
    id: str
    name: str
    rate: float
    is_active: bool

    class Config:
        from_attributes = True
