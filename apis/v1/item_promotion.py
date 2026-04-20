# shopper-beats-cart/apis/v1/item_promotion.py
from fastapi import APIRouter, Depends, HTTPException, status, Query, UploadFile, File
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import func
from datetime import datetime
from decimal import Decimal
from typing import List, Optional
from utils.product_client import get_product_info, validate_sku_with_product_service
from service.discount_service import DiscountService
import openpyxl
import io
import uuid
from utils.gcp_config import GCP_BUCKET, upload_bytes_to_gcs
from tasks import bulk_import_promotions_task, app as celery_app
from celery.result import AsyncResult
from models.background_task import BackgroundTask

from deps import get_db
from models.item_promotion import ItemPromotion, DiscountType
from schemas.item_promotion import (
    ItemPromotionCreate,
    ItemPromotionUpdate,
    ItemPromotionResponse,
    PromotionValidationRequest,
    PromotionValidationResponse,
    BulkPromotionResult,
    AsyncImportResponse,
)
from JWTMiddleware import get_current_user
from service.discount_service import download_template, bulk_import
router = APIRouter()


@router.post(
    "/create",
    response_model=ItemPromotionResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_promotion(
    payload: ItemPromotionCreate,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Create a new auto-applied promotion (Admin only)"""
    # Check user permissions (add your admin check logic)
    # if not current_user.get("is_admin", False):
    #     raise HTTPException(status_code=403, detail="Admin access required")
    
    # Check for date conflicts
    overlap_query = select(ItemPromotion).where(
        ItemPromotion.name == payload.name,
        ItemPromotion.start_date <= payload.end_date,
        ItemPromotion.end_date >= payload.start_date,
        ItemPromotion.is_active == True,
        ItemPromotion.is_deleted == False,
    )
    
    result = await db.execute(overlap_query)
    existing = result.scalar_one_or_none()
    
    if existing:
        raise HTTPException(
            status_code=400,
            detail=f"Active promotion '{payload.name}' already exists in this date range"
        )
    
    # Validate SKUs
    applicable_products = payload.applicable_products or []
    for sku in applicable_products:
        await validate_sku_with_product_service(sku)
    
    # Create promotion
    promotion_data = payload.model_dump()
    promotion_data["created_by"] = current_user.get("user_id")
    
    promotion = ItemPromotion(**promotion_data)
    db.add(promotion)
    await db.commit()
    await db.refresh(promotion)
    
    return promotion


@router.post(
    "/import-promotions",
    response_model=AsyncImportResponse,
    status_code=status.HTTP_202_ACCEPTED, 
)
async def bulk_import_promotions(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Create multiple promotions from Excel file (Offloaded to Celery)"""
    return await bulk_import(file, db, current_user)


@router.get("/import-status/{job_id}")
async def get_import_status(
    job_id: str,
    db: AsyncSession = Depends(get_db)
):
    """Check the status of a bulk import job using DB tracking"""
    result = await db.execute(
        select(BackgroundTask).where(BackgroundTask.id == job_id)
    )
    bg_task = result.scalar_one_or_none()
    
    if not bg_task:
        raise HTTPException(status_code=404, detail="Import job not found")
        
    return {
        "job_id": bg_task.id,
        "celery_task_id": bg_task.task_id,
        "status": bg_task.status,
        "created_at": bg_task.created_at,
        "updated_at": bg_task.updated_at,
        "result_info": bg_task.task_info
    }



@router.post("/export-template")
async def export_template():
    """Download Excel template for bulk promotion import"""
    return download_template()

@router.get("/export-promotions")
async def export_promotions(
    db: AsyncSession = Depends(get_db),
    active_only: bool = Query(False, description="Export only active promotions"),
):
    """Export all promotions to Excel file"""

    query = select(ItemPromotion).where(ItemPromotion.is_deleted == False)

    if active_only:
        now = datetime.now()
        query = query.where(
            ItemPromotion.is_active == True,
            ItemPromotion.start_date <= now,
            ItemPromotion.end_date >= now
        )

    query = query.order_by(ItemPromotion.created_at.desc())
    result = await db.execute(query)
    promotions = result.scalars().all()

    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "Promotions Export"

    headers = [
        "id",
        "name", "description", "discount_type", "discount_value",
        "applicable_products", "applicable_categories", "applicable_brands",
        "min_quantity", "max_quantity", "min_order_value",
        "start_date", "end_date", "usage_limit", "per_user_limit",
        "priority", "is_active", "times_used", "created_at", "updated_at"
    ]
    for col, header in enumerate(headers, 1):
        sheet.cell(row=1, column=col, value=header)

    def _ids_to_str(lst):
        return ",".join(lst) if lst else ""

    for row, p in enumerate(promotions, 2):
        sheet.cell(row=row, column=1,  value=str(p.id))
        sheet.cell(row=row, column=2,  value=p.name)
        sheet.cell(row=row, column=3,  value=p.description or "")
        sheet.cell(row=row, column=4,  value=p.discount_type.value)
        sheet.cell(row=row, column=5,  value=float(p.discount_value))
        sheet.cell(row=row, column=6,  value=_ids_to_str(p.applicable_products))
        sheet.cell(row=row, column=7,  value=_ids_to_str(p.applicable_categories))
        sheet.cell(row=row, column=8,  value=_ids_to_str(p.applicable_brands))
        sheet.cell(row=row, column=9,  value=p.min_quantity)
        sheet.cell(row=row, column=10, value=p.max_quantity or "")
        sheet.cell(row=row, column=11, value=float(p.min_order_value) if p.min_order_value else "")
        sheet.cell(row=row, column=12, value=p.start_date.isoformat())
        sheet.cell(row=row, column=13, value=p.end_date.isoformat())
        sheet.cell(row=row, column=14, value=p.usage_limit or "")
        sheet.cell(row=row, column=15, value=p.per_user_limit or "")
        sheet.cell(row=row, column=16, value=p.priority)
        sheet.cell(row=row, column=17, value="true" if p.is_active else "false")
        sheet.cell(row=row, column=18, value=p.times_used)
        sheet.cell(row=row, column=19, value=p.created_at.isoformat() if p.created_at else "")
        sheet.cell(row=row, column=20, value=p.updated_at.isoformat() if p.updated_at else "")
    
    # Save to BytesIO
    excel_buffer = io.BytesIO()
    workbook.save(excel_buffer)
    excel_buffer.seek(0)
    
    # Generate filename with timestamp
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"promotions_export_{timestamp}.xlsx"
    
    # Return file as streaming response
    return StreamingResponse(
        io.BytesIO(excel_buffer.read()),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )


@router.get("/active", response_model=List[ItemPromotionResponse])
async def get_active_promotions(
    db: AsyncSession = Depends(get_db),
):
    """
    Get all active item promotions without pagination.
    Primarily used by the product service to evaluate promotions in bulk.
    """
    now = datetime.now()
    
    query = select(ItemPromotion).where(
        ItemPromotion.is_active == True,
        ItemPromotion.is_deleted == False,
        ItemPromotion.start_date <= now,
        ItemPromotion.end_date >= now
    ).order_by(
        ItemPromotion.priority.desc(),
        ItemPromotion.discount_value.desc()
    )
    
    result = await db.execute(query)
    promotions = result.scalars().all()
    
    response_promotions = []
    for promo in promotions:
        promo_dict = {c.name: getattr(promo, c.name) for c in promo.__table__.columns}
        promo_dict["is_valid"] = promo.is_valid
        response_promotions.append(ItemPromotionResponse(**promo_dict))
    
    return response_promotions


@router.get("/list", response_model=List[ItemPromotionResponse])
async def list_promotions(
    db: AsyncSession = Depends(get_db),
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
):
    """List all item promotions (Public/Admin)"""
    query = select(ItemPromotion).where(
        ItemPromotion.is_deleted == False
    )
    
    # Get total count
    count_query = select(func.count()).select_from(query.subquery())
    total = await db.scalar(count_query)
    
    # Pagination
    offset = (page - 1) * limit
    query = query.order_by(
        ItemPromotion.priority.desc(),
        ItemPromotion.created_at.desc()
    ).offset(offset).limit(limit)
    
    result = await db.execute(query)
    promotions = result.scalars().all()
    
    # Add is_valid flag to each promotion
    response_promotions = []
    for promo in promotions:
        promo_dict = {c.name: getattr(promo, c.name) for c in promo.__table__.columns}
        promo_dict["is_valid"] = promo.is_valid
        response_promotions.append(ItemPromotionResponse(**promo_dict))
    
    return response_promotions


@router.get("/{promotion_id}", response_model=ItemPromotionResponse)
async def get_promotion(
    promotion_id: str,
    db: AsyncSession = Depends(get_db),
):
    """Get promotion details by ID"""
    result = await db.execute(
        select(ItemPromotion).where(ItemPromotion.id == promotion_id,ItemPromotion.is_deleted == False)
    )
    promotion = result.scalar_one_or_none()
    
    if not promotion:
        raise HTTPException(status_code=404, detail="Promotion not found")
    
    return promotion


@router.put("/{promotion_id}", response_model=ItemPromotionResponse)
async def update_promotion(
    promotion_id: str,
    payload: ItemPromotionUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Update a promotion (Admin only)"""
    # if not current_user.get("is_admin", False):
    #     raise HTTPException(status_code=403, detail="Admin access required")
    
    result = await db.execute(
        select(ItemPromotion).where(ItemPromotion.id == promotion_id)
    )
    promotion = result.scalar_one_or_none()
    
    if not promotion:
        raise HTTPException(status_code=404, detail="Promotion not found")
    
    if promotion.is_deleted:
        raise HTTPException(status_code=400, detail="Cannot update deleted promotion")
    
    # Validate SKUs if being updated
    if payload.applicable_products is not None:
        for sku in payload.applicable_products:
            await validate_sku_with_product_service(sku)
    
    # Update fields
    update_data = payload.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(promotion, field, value)
    
    promotion.updated_by = current_user.get("user_id")
    
    await db.commit()
    await db.refresh(promotion)
    
    return promotion


@router.delete("/{promotion_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_promotion(
    promotion_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Delete/Deactivate a promotion (Admin only)"""
    
    # if not current_user.get("is_admin", False):
    #     raise HTTPException(status_code=403, detail="Admin access required")
    
    result = await db.execute(
        select(ItemPromotion).where(ItemPromotion.id == promotion_id)
    )
    promotion = result.scalar_one_or_none()
    
    if not promotion:
        raise HTTPException(status_code=404, detail="Promotion not found")
    
    # Soft delete (set inactive)
    promotion.is_active = False
    promotion.is_deleted = True
    promotion.deleted_at = datetime.utcnow()
    promotion.deleted_by = current_user.get("user_id")
    promotion.updated_by = current_user.get("user_id")
    
    await db.commit()


@router.post("/validate", response_model=PromotionValidationResponse)
async def validate_promotion_for_product(
    payload: PromotionValidationRequest,
    db: AsyncSession = Depends(get_db),
):
    """
    Validate which promotion applies to a product
    (Used by frontend to show discounted price on product page)
    """
    
    discount_service = DiscountService(db)
    
    # Get best promotion for this product
    best_promo = await discount_service.get_best_promotion(
        product_id=payload.product_id,
        category_id=payload.category_id,
        brand_id=payload.brand_id,
        quantity=payload.quantity,
        unit_price=Decimal(str(payload.unit_price))
    )
    
    if not best_promo:
        return PromotionValidationResponse(
            applicable=False,
            message="No promotions available for this product"
        )
    
    promotion = best_promo["promotion"]
    
    return PromotionValidationResponse(
        applicable=True,
        message=f"'{promotion.name}' promotion available",
        promotion=promotion,
        discount_per_unit=best_promo["discount_per_unit"],
        discounted_price=best_promo["discounted_unit_price"]
    )


@router.get("/product/{product_id}/promotions")
async def get_product_promotions(
    product_id: str,
    db: AsyncSession = Depends(get_db),
):
    """Get all applicable promotions for a specific product"""
    
    discount_service = DiscountService(db)
    
    # Fetch product info to get category/brand
    product_data = await get_product_info(product_id)
    
    if not product_data:
        raise HTTPException(status_code=404, detail="Product not found")
    
    category_id = product_data.get("category_id")
    brand_id = product_data.get("brand_id")
    
    # Find all applicable promotions
    promotions = await discount_service.find_applicable_promotions(
        product_id=product_id,
        category_id=category_id,
        brand_id=brand_id,
        quantity=1,
        unit_price=Decimal(str(product_data.get("price", 0)))
    )
    
    # Format response
    promotion_list = []
    for promo in promotions:
        # Calculate discount for this product
        if promo.discount_type == DiscountType.PERCENTAGE:
            discount_amount = Decimal(str(product_data["price"])) * (promo.discount_value / Decimal("100"))
        else:
            discount_amount = promo.discount_value
        
        discounted_price = Decimal(str(product_data["price"])) - discount_amount
        
        promotion_list.append({
            "id": promo.id,
            "name": promo.name,
            "description": promo.description,
            "discount_type": promo.discount_type.value,
            "discount_value": float(promo.discount_value),
            "discount_amount": float(discount_amount),
            "original_price": float(product_data["price"]),
            "discounted_price": float(discounted_price),
            "valid_from": promo.start_date,
            "valid_to": promo.end_date,
            "priority": promo.priority,
            "min_quantity": promo.min_quantity
        })
    
    # Sort by discount amount (highest first)
    promotion_list.sort(key=lambda x: x["discount_amount"], reverse=True)
    
    return {
        "product_id": product_id,
        "product_name": product_data.get("title"),
        "base_price": float(product_data["price"]),
        "applicable_promotions": promotion_list,
        "best_promotion": promotion_list[0] if promotion_list else None
    }