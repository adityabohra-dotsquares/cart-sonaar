from pydantic import BaseModel, Field
from typing import Optional
from datetime import datetime


class ReviewCreate(BaseModel):
    reviewer_name: str = Field(..., example="John Doe")
    rating: int = Field(..., ge=1, le=5, example=5)
    comment: Optional[str] = Field(None, example="Excellent product!")


class ReviewOut(BaseModel):
    id: str
    product_id: str
    reviewer_name: str
    rating: int
    comment: Optional[str]
    created_at: datetime

    class Config:
        from_attributes = True


# ---------------- REVIEW UPDATE SCHEMA ----------------
class ReviewUpdate(BaseModel):
    reviewer_name: Optional[str] = Field(None, example="John Doe")
    rating: Optional[int] = Field(None, ge=1, le=5, example=4)
    comment: Optional[str] = Field(None, example="Great product, fast delivery!")
