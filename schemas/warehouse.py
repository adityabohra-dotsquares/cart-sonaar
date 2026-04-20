from pydantic import BaseModel, Field
from typing import List,Optional


class WarehouseBase(BaseModel):
    product_id: str
    warehouse_id: str
    quantity: int
    name: Optional[str] = None
    location: Optional[str] = None


class WarehouseStockCreate(BaseModel):
    product_id: str
    quantity: int


class WarehouseCreate(BaseModel):
    name: str
    location: str | None = None
    stocks: List[WarehouseStockCreate] = []


class WarehouseStatusUpdate(BaseModel):
    status: str
