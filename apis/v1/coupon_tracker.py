# shopper-beats-cart/apis/v1/coupon_tracker.py
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from typing import List, Optional
from sqlalchemy.future import select
from models.coupon_usage import CouponUsage

from deps import get_db
from service.coupon_tracker import CouponTrackerService
from schemas.coupon_usage import (
    ValidateCouponRequest,
    ValidateCouponResponse,
    CalculateFinalAmountRequest,
    CalculateFinalAmountResponse,
    MarkCouponUsedRequest,
    CouponUsageResponse
)

router = APIRouter()


@router.post("/validate", response_model=ValidateCouponResponse)
async def validate_coupon(
    request: ValidateCouponRequest,
    db: AsyncSession = Depends(get_db),
):
    """
    Validate if a coupon is applicable for a user + order/cart
    
    - Checks: coupon validity, dates, usage limits, user limits
    - Returns: coupon_id if valid, reason if invalid
    """
    tracker = CouponTrackerService(db)
    return await tracker.validate_coupon(request)


@router.post("/calculate", response_model=CalculateFinalAmountResponse)
async def calculate_final_amount(
    request: CalculateFinalAmountRequest,
    db: AsyncSession = Depends(get_db),
):
    """
    Calculate payable amount after applying coupon
    
    - Input: coupon_id, base_amount, currency
    - Returns: final_amount, discount_amount
    """
    tracker = CouponTrackerService(db)
    
    try:
        return await tracker.calculate_final_amount(request)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/mark-used", response_model=Optional[CouponUsageResponse])
async def mark_coupon_used(
    request: MarkCouponUsedRequest,
    db: AsyncSession = Depends(get_db),
):
    """
    Finalize coupon usage after payment is captured
    
    - Only call after successful payment
    - Updates coupon usage stats
    - Returns updated coupon usage record
    """
    tracker = CouponTrackerService(db)
    
    try:
        return await tracker.mark_coupon_used(request)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete("/release/{coupon_usage_id}")
async def release_coupon_reservation(
    coupon_usage_id: str,
    db: AsyncSession = Depends(get_db),
):
    """
    Release coupon reservation (when cart is cleared or coupon removed)
    """
    tracker = CouponTrackerService(db)
    
    await tracker.release_coupon_reservation(coupon_usage_id)
    
    return {"message": "Coupon reservation released successfully"}


@router.get("/user/{user_id}/history", response_model=List[CouponUsageResponse])
async def get_user_coupon_history(
    user_id: str,
    db: AsyncSession = Depends(get_db),
):
    """Get user's coupon usage history"""
    tracker = CouponTrackerService(db)
    
    history = await tracker.get_user_coupon_history(user_id)
    return history


@router.get("/usage/{coupon_usage_id}", response_model=CouponUsageResponse)
async def get_coupon_usage(
    coupon_usage_id: str,
    db: AsyncSession = Depends(get_db),
):
    """Get specific coupon usage record"""
    
    result = await db.execute(
        select(CouponUsage).where(CouponUsage.id == coupon_usage_id)
    )
    usage = result.scalar_one_or_none()
    
    if not usage:
        raise HTTPException(status_code=404, detail="Coupon usage not found")
    
    return usage