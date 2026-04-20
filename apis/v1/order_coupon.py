# shopper-beats-cart/apis/v1/order_coupon.py
from fastapi import APIRouter, Depends, HTTPException, status, Query, UploadFile, File
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import func
from datetime import datetime
from decimal import Decimal
from typing import List
import openpyxl
import io
from openpyxl.worksheet.datavalidation import DataValidation
# Get applied discounts for this coupon
from models.applied_discount import AppliedDiscount
from service.discount_service import DiscountService
from utils.product_client import validate_sku_with_product_service

from deps import get_db
from models.order_coupon import OrderCoupon, DiscountType
from schemas.order_coupon import (
    OrderCouponCreate,
    OrderCouponUpdate,
    OrderCouponResponse,
    CouponValidationRequest,
    CouponValidationResponse,
    BulkCouponResult,
)
from JWTMiddleware import get_current_user

router = APIRouter()


@router.post(
    "/create",
    response_model=OrderCouponResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_coupon(
    payload: OrderCouponCreate,
    db: AsyncSession = Depends(get_db),
    # current_user: dict = Depends(get_current_user),
):
    """Create a new order coupon (Admin only)"""
    # if not current_user.get("is_admin", False):
    #     raise HTTPException(status_code=403, detail="Admin access required")
    
    # Check for duplicate code
    result = await db.execute(
        select(OrderCoupon).where(
            func.upper(OrderCoupon.code) == payload.code.upper()
        )
    )
    existing = result.scalar_one_or_none()
    
    if existing:
        raise HTTPException(
            status_code=400,
            detail=f"Coupon code '{payload.code}' already exists"
        )
    
    # For percentage discounts, max_discount_amount is required
    if payload.discount_type == DiscountType.PERCENTAGE and not payload.max_discount_amount:
        raise HTTPException(
            status_code=400,
            detail="max_discount_amount is required for percentage discounts"
        )
    
    # Validate SKUs
    for sku_field in ['applicable_products', 'excluded_products']:
        skus = getattr(payload, sku_field)
        if skus:
            for sku in skus:
                await validate_sku_with_product_service(sku)
    
    # Create coupon
    coupon_data = payload.model_dump()
    # coupon_data["created_by"] = current_user.get("user_id")
    
    coupon = OrderCoupon(**coupon_data)
    db.add(coupon)
    await db.commit()
    await db.refresh(coupon)
    
    return coupon


@router.get("/list", response_model=List[OrderCouponResponse])
async def list_coupons(
    db: AsyncSession = Depends(get_db),
    active_only: bool = Query(True, description="Show only active coupons"),
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
):
    """List all order coupons"""
    query = select(OrderCoupon)
    print("LISTING......")
    
    if active_only:
        now = datetime.now()
        query = query.where(
            OrderCoupon.is_active == True,
            OrderCoupon.start_date <= now,
            OrderCoupon.end_date >= now
        )
    
    # Get total count
    count_query = select(func.count()).select_from(query.subquery())
    total = await db.scalar(count_query)
    
    # Pagination
    offset = (page - 1) * limit
    query = query.order_by(OrderCoupon.created_at.desc()).offset(offset).limit(limit)
    
    result = await db.execute(query)
    coupons = result.scalars().all()

    # Add is_valid flag
    response_coupons = []
    for coupon in coupons:
        coupon_dict = {c.name: getattr(coupon, c.name) for c in coupon.__table__.columns}
        coupon_dict["is_valid"] = coupon.is_valid
        response_coupons.append(OrderCouponResponse(**coupon_dict))
    
    return response_coupons




@router.get("/code/{coupon_code}", response_model=OrderCouponResponse)
async def get_coupon_by_code(
    coupon_code: str,
    db: AsyncSession = Depends(get_db),
):
    """Get coupon details by code (Public)"""
    result = await db.execute(
        select(OrderCoupon).where(
            func.upper(OrderCoupon.code) == coupon_code.upper()
        )
    )
    coupon = result.scalar_one_or_none()
    
    if not coupon:
        raise HTTPException(status_code=404, detail="Coupon not found")
    
    return coupon


@router.put("/{coupon_id}", response_model=OrderCouponResponse)
async def update_coupon(
    coupon_id: str,
    payload: OrderCouponUpdate,
    db: AsyncSession = Depends(get_db),
    # current_user: dict = Depends(get_current_user),
):
    """Update a coupon (Admin only)"""
    print("UPDATING......")
    # if not current_user.get("is_admin", False):
    #     raise HTTPException(status_code=403, detail="Admin access required")
    
    result = await db.execute(
        select(OrderCoupon).where(OrderCoupon.id == coupon_id)
    )
    coupon = result.scalar_one_or_none()
    
    if not coupon:
        raise HTTPException(status_code=404, detail="Coupon not found")
    
    # Check if code is being changed
    if payload.code and payload.code.upper() != coupon.code.upper():
        # Check for duplicate
        duplicate = await db.execute(
            select(OrderCoupon).where(
                func.upper(OrderCoupon.code) == payload.code.upper(),
                OrderCoupon.id != coupon_id
            )
        )
        if duplicate.scalar_one_or_none():
            raise HTTPException(
                status_code=400,
                detail=f"Coupon code '{payload.code}' already exists"
            )
    
    # Validate SKUs if being updated
    for sku_field in ['applicable_products', 'excluded_products']:
        skus = getattr(payload, sku_field)
        if skus is not None:
            for sku in skus:
                await validate_sku_with_product_service(sku)

    # Update fields
    update_data = payload.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(coupon, field, value)
    
    # coupon.updated_by = current_user.get("user_id")
    
    await db.commit()
    await db.refresh(coupon)
    
    return coupon


@router.delete("/{coupon_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_coupon(
    coupon_id: str,
    db: AsyncSession = Depends(get_db),
    # current_user: dict = Depends(get_current_user),
):
    """Delete/Deactivate a coupon (Admin only)"""
    print("DELETING......")
    # if not current_user.get("is_admin", False):
    #     raise HTTPException(status_code=403, detail="Admin access required")
    
    result = await db.execute(
        select(OrderCoupon).where(OrderCoupon.id == coupon_id)
    )
    coupon = result.scalar_one_or_none()
    
    if not coupon:
        raise HTTPException(status_code=404, detail="Coupon not found")
    
    # Soft delete
    coupon.is_active = False
    # coupon.updated_by = current_user.get("user_id")
    
    await db.commit()


@router.post("/validate", response_model=CouponValidationResponse)
async def validate_coupon(
    payload: CouponValidationRequest,
    db: AsyncSession = Depends(get_db),
):
    """
    Validate if a coupon can be applied
    (Used by frontend to validate before applying)
    """
    
    discount_service = DiscountService(db)
    
    # Get coupon by code
    result = await db.execute(
        select(OrderCoupon).where(
            func.upper(OrderCoupon.code) == payload.coupon_code.upper()
        )
    )
    coupon = result.scalar_one_or_none()
    
    if not coupon:
        return CouponValidationResponse(
            is_valid=False,
            message="Invalid coupon code"
        )
    
    # Check basic validity
    if not coupon.is_valid:
        return CouponValidationResponse(
            is_valid=False,
            message="Coupon is not active"
        )
    
    now = datetime.now()
    if not (coupon.start_date <= now <= coupon.end_date):
        return CouponValidationResponse(
            is_valid=False,
            message="Coupon is expired or not yet active"
        )
    
    # Check usage limits
    if coupon.usage_limit and coupon.times_used >= coupon.usage_limit:
        return CouponValidationResponse(
            is_valid=False,
            message="Coupon usage limit reached"
        )
    
    # Check minimum order value
    if coupon.min_order_value and payload.cart_total < float(coupon.min_order_value):
        return CouponValidationResponse(
            is_valid=False,
            message=f"Minimum order value of ₹{coupon.min_order_value} required"
        )
    
    # Calculate discount amount
    discount_amount = coupon.calculate_discount(payload.cart_total)
    
    if discount_amount <= 0:
        return CouponValidationResponse(
            is_valid=False,
            message="Coupon not applicable to cart"
        )
    
    return CouponValidationResponse(
        is_valid=True,
        message="Coupon is valid and applicable",
        coupon=coupon,
        discount_amount=Decimal(str(discount_amount)),
        applicable_cart_total=Decimal(str(payload.cart_total))
    )


@router.get("/stats/{coupon_id}")
async def get_coupon_stats(
    coupon_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Get coupon usage statistics (Admin only)"""
    if not current_user.get("is_admin", False):
        raise HTTPException(status_code=403, detail="Admin access required")
    
    result = await db.execute(
        select(OrderCoupon).where(OrderCoupon.id == coupon_id)
    )
    coupon = result.scalar_one_or_none()
    
    if not coupon:
        raise HTTPException(status_code=404, detail="Coupon not found")
    
    stats_query = select(
        func.count(AppliedDiscount.id).label("total_redemptions"),
        func.sum(AppliedDiscount.discount_amount).label("total_discount_given")
    ).where(
        AppliedDiscount.coupon_id == coupon_id,
        AppliedDiscount.is_active == True
    )
    
    stats_result = await db.execute(stats_query)
    stats = stats_result.first()
    
    # Calculate redemption rate
    redemption_rate = 0
    if coupon.usage_limit:
        redemption_rate = (coupon.times_used / coupon.usage_limit) * 100
    
    return {
        "coupon_id": coupon.id,
        "coupon_code": coupon.code,
        "coupon_name": coupon.name,
        "stats": {
            "times_used": coupon.times_used,
            "usage_limit": coupon.usage_limit,
            "redemption_rate": round(redemption_rate, 2),
            "total_redemptions": stats.total_redemptions or 0,
            "total_discount_given": float(stats.total_discount_given or 0),
            "remaining_uses": (coupon.usage_limit - coupon.times_used) if coupon.usage_limit else "Unlimited",
            "validity": {
                "start_date": coupon.start_date,
                "end_date": coupon.end_date,
                "days_remaining": (coupon.end_date - datetime.now()).days if coupon.end_date > datetime.now() else 0
            }
        }
    }

@router.post("/export-template")
async def export_coupon_template():
    """Export coupon template Excel file with sample data and instructions"""
    # Create Excel workbook with multiple sheets
    workbook = openpyxl.Workbook()
    
    # Remove default sheet
    workbook.remove(workbook.active)
    
    # Create Template sheet
    template_sheet = workbook.create_sheet("Coupon Template")
    
    # Define headers with asterisk for required fields
    headers = [
        "code*", "name*", "description", "discount_type*", "discount_value*",
        "max_discount_amount", "min_order_value",
        "applicable_categories", "applicable_brands", "applicable_products",
        "excluded_products", "start_date*", "end_date*", "usage_limit",
        "per_user_limit", "is_active"
    ]
    
    # Write headers with formatting
    for col, header in enumerate(headers, 1):
        cell = template_sheet.cell(row=1, column=col, value=header)
        cell.font = openpyxl.styles.Font(bold=True, color="FFFFFF")
        cell.fill = openpyxl.styles.PatternFill(start_color="366092", end_color="366092", fill_type="solid")
        cell.alignment = openpyxl.styles.Alignment(horizontal="center")
    
    # Add sample data rows
    sample_data = [
        [
            "SUMMER20", "Summer Sale 20%", "Get 20% off on summer collection",
            "percentage", 20, 500, 1000,
            "cat_123,cat_456", "", "", "prod_789",
            "2024-06-01T00:00:00", "2024-08-31T23:59:59", 1000, 3, True
        ],
        [
            "WELCOME500", "Welcome Discount", "₹500 off for new customers",
            "fixed", 500, "", 2000,
            "", "", "", "",
            "2024-01-01T00:00:00", "2024-12-31T23:59:59", 500, 1, True
        ],
        [
            "BRAND10", "Brand Discount", "10% off on selected brands",
            "percentage", 10, 200, 500,
            "", "brand_456,brand_789", "", "",
            "2024-08-01T00:00:00", "2024-08-31T23:59:59", 300, 2, True
        ],
    ]
    
    # Write sample data
    for row_idx, row_data in enumerate(sample_data, 2):
        for col_idx, value in enumerate(row_data, 1):
            cell = template_sheet.cell(row=row_idx, column=col_idx, value=value)
            # Alternate row colors
            if row_idx % 2 == 0:
                cell.fill = openpyxl.styles.PatternFill(start_color="F2F2F2", end_color="F2F2F2", fill_type="solid")
    
    # Auto-adjust column widths
    for column in template_sheet.columns:
        max_length = 0
        column_letter = column[0].column_letter
        for cell in column:
            try:
                if len(str(cell.value)) > max_length:
                    max_length = len(str(cell.value))
            except:
                pass
        adjusted_width = min(max_length + 2, 50)
        template_sheet.column_dimensions[column_letter].width = adjusted_width
    
    # Add Data Validation
    # 1. Discount Type Dropdown (Column D)
    dv_type = DataValidation(type="list", formula1='"percentage,fixed"', allow_blank=False)
    dv_type.error ='Your entry is not in the list'
    dv_type.errorTitle = 'Invalid Entry'
    dv_type.prompt = 'Please select from the list'
    dv_type.promptTitle = 'Discount Type'
    template_sheet.add_data_validation(dv_type)
    dv_type.add('D2:D100')

    # 2. Is Active Dropdown (Column P)
    dv_active = DataValidation(type="list", formula1='"TRUE,FALSE"', allow_blank=True)
    template_sheet.add_data_validation(dv_active)
    dv_active.add('P2:P100')

    # 3. Discount Value Numeric Validation (Column E)
    dv_val = DataValidation(type="decimal", operator="greaterThan", formula1=0)
    dv_val.error = 'Value must be greater than 0'
    dv_val.errorTitle = 'Invalid Value'
    template_sheet.add_data_validation(dv_val)
    dv_val.add('E2:E100')

    # 4. Max Discount/Min Order (Columns F, G)
    dv_pos = DataValidation(type="decimal", operator="greaterThanOrEqual", formula1=0)
    template_sheet.add_data_validation(dv_pos)
    dv_pos.add('F2:G100')

    # 5. Dates (Columns L, M)
    dv_date = DataValidation(type="date")
    dv_date.error = 'Must be a valid date'
    dv_date.errorTitle = 'Invalid Date'
    template_sheet.add_data_validation(dv_date)
    dv_date.add('L2:M100')

    # 6. Usage Limits (Columns N, O)
    dv_int = DataValidation(type="whole", operator="greaterThanOrEqual", formula1=0)
    template_sheet.add_data_validation(dv_int)
    dv_int.add('N2:O100')
    
    # Create Instructions sheet
    instructions_sheet = workbook.create_sheet("Instructions")
    
    instructions = [
        ["COUPON TEMPLATE INSTRUCTIONS", ""],
        ["", ""],
        ["REQUIRED FIELDS (marked with *):", ""],
        ["• code*", "Unique coupon code (e.g., SUMMER20, WELCOME500)"],
        ["• name*", "Display name for the coupon"],
        ["• discount_type*", "Must be 'percentage' or 'fixed_amount'"],
        ["• discount_value*", "Discount amount (20 for 20% or 500 for ₹500)"],
        ["• start_date*", "Start date in ISO format (YYYY-MM-DDTHH:MM:SS)"],
        ["• end_date*", "End date in ISO format (YYYY-MM-DDTHH:MM:SS)"],
        ["", ""],
        ["OPTIONAL FIELDS:", ""],
        ["• description", "Coupon description for customers"],
        ["• max_discount_amount", "Maximum discount cap for percentage coupons"],
        ["• min_order_value", "Minimum order value to apply coupon"],
        ["• applicable_categories", "Comma-separated category IDs (cat_123,cat_456) — leave empty for all"],
        ["• applicable_brands", "Comma-separated brand IDs — leave empty for all"],
        ["• applicable_products", "Comma-separated product IDs (inclusion) — leave empty for all"],
        ["• excluded_products", "Comma-separated product IDs to always exclude"],
        ["• usage_limit", "Total number of times coupon can be used"],
        ["• per_user_limit", "Maximum uses per user (default: 1)"],
        ["• is_active", "TRUE or FALSE (default: TRUE)"],
        ["", ""],
        ["IMPORTANT NOTES:", ""],
        ["• Dates must be in ISO format: 2024-06-01T00:00:00", ""],
        ["• Discount types: 'percentage' or 'fixed_amount' only", ""],
        ["• Coupon codes must be unique", ""],
        ["• For percentage discounts, value should be 1-100", ""],
        ["• For fixed_amount discounts, value is in currency units", ""],
        ["• Categories and products should be comma-separated", ""],
        ["• Sample data is provided in the template sheet", ""]
    ]
    
    # Write instructions
    for row_idx, (instruction, detail) in enumerate(instructions, 1):
        cell_a = instructions_sheet.cell(row=row_idx, column=1, value=instruction)
        cell_b = instructions_sheet.cell(row=row_idx, column=2, value=detail)
        
        # Format headers
        if "INSTRUCTIONS" in instruction or "FIELDS" in instruction or "NOTES" in instruction:
            cell_a.font = openpyxl.styles.Font(bold=True, size=14, color="366092")
        elif instruction.startswith("•"):
            cell_a.font = openpyxl.styles.Font(bold=True)
    
    # Adjust column widths for instructions
    instructions_sheet.column_dimensions['A'].width = 40
    instructions_sheet.column_dimensions['B'].width = 60
    
    # Save to BytesIO
    excel_buffer = io.BytesIO()
    workbook.save(excel_buffer)
    excel_buffer.seek(0)
    
    # Generate filename
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"coupon_template_{timestamp}.xlsx"
    
    # Return file as streaming response
    return StreamingResponse(
        io.BytesIO(excel_buffer.read()),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )


@router.post("/import-coupons", response_model=BulkCouponResult)
async def import_coupons(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
):
    """Import coupons from Excel file with column header mapping"""
    print("STARTING IMPORT")
    # Validate file type
    if not file.filename.endswith(('.xlsx', '.xls')):
        raise HTTPException(
            status_code=400,
            detail="Invalid file format. Please upload an Excel file (.xlsx or .xls)"
        )
    # Validate file size (10MB limit)
    MAX_FILE_SIZE = 10 * 1024 * 1024  # 10MB
    file_content = await file.read()
    if len(file_content) > MAX_FILE_SIZE:
        raise HTTPException(
            status_code=400,
            detail="File size exceeds 10MB limit"
        )
    print("STARTING IMPORT 11")
    
    try:
        # Load workbook
        workbook = openpyxl.load_workbook(io.BytesIO(file_content))
        sheet = workbook.active
        
        # Get header row (first row)
        headers = []
        for cell in sheet[1]:
            if cell.value:
                headers.append(str(cell.value).strip().lower().replace('*', ''))
        
        # Required headers mapping
        required_headers = {
            'code': ['code', 'coupon_code'],
            'name': ['name', 'coupon_name'],
            'discount_type': ['discount_type', 'type'],
            'discount_value': ['discount_value', 'value'],
            'start_date': ['start_date', 'start'],
            'end_date': ['end_date', 'end']
        }
        print("STARTING IMPORT 11")

        
        # Optional headers mapping
        optional_headers = {
            'description': ['description', 'desc'],
            'max_discount_amount': ['max_discount_amount', 'max_discount'],
            'min_order_value': ['min_order_value', 'min_order'],
            'applicable_categories': ['applicable_categories', 'categories'],
            'applicable_brands': ['applicable_brands', 'brands'],
            'applicable_products': ['applicable_products', 'products'],
            'excluded_products': ['excluded_products', 'excluded'],
            'usage_limit': ['usage_limit', 'limit'],
            'per_user_limit': ['per_user_limit', 'user_limit'],
            'is_active': ['is_active', 'active']
        }
        
        # Find column indices
        column_mapping = {}
        print("STARTING IMPORT 12")

        
        # Check required headers
        missing_headers = []
        for field, possible_names in required_headers.items():
            found = False
            for i, header in enumerate(headers):
                if header in possible_names:
                    column_mapping[field] = i
                    found = True
                    break
            if not found:
                missing_headers.append(field)
        print("STARTING IMPORT 20")
        
        if missing_headers:
            raise HTTPException(
                status_code=400,
                detail=f"Missing required headers: {', '.join(missing_headers)}"
            )
        
        print("STARTING IMPORT 21")
        # Map optional headers
        for field, possible_names in optional_headers.items():
            for i, header in enumerate(headers):
                if header in possible_names:
                    column_mapping[field] = i
                    break
        
        print("STARTING IMPORT 13")

        # Process rows
        coupons_data = []
        failed_coupons = []
        print("STARTING IMPORT 1")
        
        for row_idx, row in enumerate(sheet.iter_rows(min_row=2, values_only=True), start=1):
            if not any(row):  # Skip empty rows
                continue
            
            try:
                # Extract data using column mapping
                coupon_data = {}
                
                # Required fields
                for field in required_headers.keys():
                    col_idx = column_mapping[field]
                    value = row[col_idx] if col_idx < len(row) else None
                    
                    if not value:
                        raise ValueError(f"Missing required field: {field}")
                    
                    coupon_data[field] = str(value).strip()
                
                # Optional fields
                for field in optional_headers.keys():
                    if field in column_mapping:
                        col_idx = column_mapping[field]
                        value = row[col_idx] if col_idx < len(row) else None
                        if value is not None and str(value).strip():
                            coupon_data[field] = str(value).strip()
                
                # Validate discount_type
                if coupon_data['discount_type'].lower() not in ['percentage', 'fixed']:
                    raise ValueError("discount_type must be 'percentage' or 'fixed'")
                
                # Validate discount_value
                try:
                    discount_value = float(coupon_data['discount_value'])
                    if discount_value <= 0:
                        raise ValueError("discount_value must be greater than 0")
                    coupon_data['discount_value'] = discount_value
                except ValueError:
                    raise ValueError("Invalid discount_value format")
                
                # Validate dates
                try:
                    start_date = datetime.fromisoformat(coupon_data['start_date'].replace('Z', '+00:00'))
                    end_date = datetime.fromisoformat(coupon_data['end_date'].replace('Z', '+00:00'))
                    
                    if start_date >= end_date:
                        raise ValueError("start_date must be before end_date")
                    
                    coupon_data['start_date'] = start_date
                    coupon_data['end_date'] = end_date
                except ValueError as e:
                    raise ValueError(f"Invalid date format: {str(e)}")
                
                # Process optional numeric fields
                for field in ['max_discount_amount', 'min_order_value', 'usage_limit', 'per_user_limit']:
                    if field in coupon_data:
                        try:
                            coupon_data[field] = float(coupon_data[field]) if field in ['max_discount_amount', 'min_order_value'] else int(coupon_data[field])
                        except ValueError:
                            raise ValueError(f"Invalid {field} format")
                
                # Process boolean field
                if 'is_active' in coupon_data:
                    coupon_data['is_active'] = str(coupon_data['is_active']).lower() in ['true', '1', 'yes', 'active']
                else:
                    coupon_data['is_active'] = True
                
                # ── SKU Validation ─────────────────────────────────────────────────
                for sku_field in ['applicable_products', 'excluded_products']:
                    if sku_field in coupon_data:
                        skus = [s.strip() for s in str(coupon_data[sku_field]).split(',') if s.strip()]
                        for sku in skus:
                            try:
                                await validate_sku_with_product_service(sku)
                            except HTTPException as he:
                                raise ValueError(f"{sku_field} validation failed for '{sku}': {he.detail}")
                            except Exception as e:
                                raise ValueError(f"{sku_field} validation for '{sku}' encountered an error: {str(e)}")

                # ── Brand Validation ────────────────────────────────────────────────
                if 'applicable_brands' in coupon_data:
                    brands = [b.strip() for b in str(coupon_data['applicable_brands']).split(',') if b.strip()]
                    if brands:
                        try:
                            brand_res = await validate_brands_with_product_service(brands)
                            for brand_id in brands:
                                found = any(r['found'] for r in brand_res.get('results', []) if r['identifier'] == brand_id)
                                if not found:
                                    raise ValueError(f"Invalid brand identifier: {brand_id}")
                        except ValueError as ve:
                            raise ve
                        except Exception as e:
                            raise ValueError(f"Brand validation encountered an error: {str(e)}")

                # ── Category Validation ─────────────────────────────────────────────
                if 'applicable_categories' in coupon_data:
                    categories = [c.strip() for c in str(coupon_data['applicable_categories']).split(',') if c.strip()]
                    if categories:
                        try:
                            cat_res = await validate_categories_with_product_service(categories)
                            for cat_id in categories:
                                found = any(r['found'] for r in cat_res.get('results', []) if r['identifier'] == cat_id)
                                if not found:
                                    raise ValueError(f"Invalid category identifier: {cat_id}")
                        except ValueError as ve:
                            raise ve
                        except Exception as e:
                            raise ValueError(f"Category validation encountered an error: {str(e)}")

                coupons_data.append(coupon_data)
                
            except Exception as e:
                print("STARTING IMPORT 30")
                failed_coupons.append({
                    "index": row_idx,
                    "coupon_code": row[column_mapping.get('code', 0)] if row else "Unknown",
                    "error": str(e)
                })
        
        # Create coupons in database
        success_count = 0
        print("STARTING IMPORT 2")
        
        for coupon_data in coupons_data:
            try:
                # Check for duplicate code
                result = await db.execute(
                    select(OrderCoupon).where(
                        func.upper(OrderCoupon.code) == coupon_data['code'].upper()
                    )
                )
                existing = result.scalar_one_or_none()
                
                if existing:
                    failed_coupons.append({
                        "index": coupons_data.index(coupon_data) + 1,
                        "coupon_code": coupon_data['code'],
                        "error": f"Coupon code '{coupon_data['code']}' already exists"
                    })
                    continue
                
                # Validate percentage discount requirements
                if (coupon_data['discount_type'].lower() == 'percentage' and 
                    'max_discount_amount' not in coupon_data):
                    failed_coupons.append({
                        "index": coupons_data.index(coupon_data) + 1,
                        "coupon_code": coupon_data['code'],
                        "error": "max_discount_amount is required for percentage discounts"
                    })
                    continue
                
                def _split_ids(val):
                    if not val:
                        return None
                    parts = [p.strip() for p in str(val).split(',') if p.strip()]
                    return parts if parts else None

                # Create coupon
                coupon = OrderCoupon(
                    code=coupon_data['code'],
                    name=coupon_data['name'],
                    description=coupon_data.get('description'),
                    discount_type=DiscountType.PERCENTAGE if coupon_data['discount_type'].lower() == 'percentage' else DiscountType.FIXED,
                    discount_value=coupon_data['discount_value'],
                    max_discount_amount=coupon_data.get('max_discount_amount'),
                    min_order_value=coupon_data.get('min_order_value'),
                    applicable_categories=_split_ids(coupon_data.get('applicable_categories')),
                    applicable_brands=_split_ids(coupon_data.get('applicable_brands')),
                    applicable_products=_split_ids(coupon_data.get('applicable_products')),
                    excluded_products=_split_ids(coupon_data.get('excluded_products')),
                    start_date=coupon_data['start_date'],
                    end_date=coupon_data['end_date'],
                    usage_limit=coupon_data.get('usage_limit'),
                    per_user_limit=coupon_data.get('per_user_limit', 1),
                    is_active=coupon_data.get('is_active', True)
                )
                
                db.add(coupon)
                await db.commit()
                success_count += 1
                
            except Exception as e:
                print("STARTING IMPORT 41")
                failed_coupons.append({
                    "index": coupons_data.index(coupon_data) + 1,
                    "coupon_code": coupon_data.get('code', 'Unknown'),
                    "error": str(e)
                })
                await db.rollback()
        
        return BulkCouponResult(
            success_count=success_count,
            failed_count=len(failed_coupons),
            total_count=len(coupons_data),
            failed_coupons=failed_coupons
        )
        
    except HTTPException:
        print("STARTING IMPORT 56")
        raise
    except Exception as e:
        print("STARTING IMPORT 51")
        raise HTTPException(
            status_code=500,
            detail=f"Error processing file: {str(e)}"
        )

@router.get("/export-coupons")
async def export_coupons(
    db: AsyncSession = Depends(get_db)
):
    """Export all coupons to Excel file"""
    try:
        # Build query
        query = select(OrderCoupon).order_by(OrderCoupon.created_at.desc())
        # if active_only:
        #     now = datetime.now()
        #     query = query.where(
        #         OrderCoupon.is_active == True,
        #         OrderCoupon.start_date <= now,
        #         OrderCoupon.end_date >= now
        #     )
        
        # Execute query
        result = await db.execute(query)
        coupons = result.scalars().all()
        
        # Create Excel workbook
        workbook = openpyxl.Workbook()
        sheet = workbook.active
        sheet.title = "Coupons Export"
        
        # Define headers
        headers = [
            "ID", "Code", "Name", "Description", "Discount Type", "Discount Value",
            "Max Discount Amount", "Min Order Value",
            "Applicable Categories", "Applicable Brands", "Applicable Products",
            "Excluded Products", "Start Date", "End Date", "Usage Limit",
            "Per User Limit", "Times Used", "Is Active", "Created At", "Updated At"
        ]
        
        # Write headers with formatting
        for col, header in enumerate(headers, 1):
            cell = sheet.cell(row=1, column=col, value=header)
            cell.font = openpyxl.styles.Font(bold=True, color="FFFFFF")
            cell.fill = openpyxl.styles.PatternFill(start_color="366092", end_color="366092", fill_type="solid")
            cell.alignment = openpyxl.styles.Alignment(horizontal="center")
        
        # Write data rows
        for row_idx, coupon in enumerate(coupons, 2):
            data = [
                coupon.id,
                coupon.code,
                coupon.name,
                coupon.description or "",
                coupon.discount_type.value,
                float(coupon.discount_value),
                float(coupon.max_discount_amount) if coupon.max_discount_amount else "",
                float(coupon.min_order_value) if coupon.min_order_value else "",
                ",".join(coupon.applicable_categories) if coupon.applicable_categories else "",
                ",".join(coupon.applicable_brands) if coupon.applicable_brands else "",
                ",".join(coupon.applicable_products) if coupon.applicable_products else "",
                ",".join(coupon.excluded_products) if coupon.excluded_products else "",
                coupon.start_date.strftime("%Y-%m-%d %H:%M:%S"),
                coupon.end_date.strftime("%Y-%m-%d %H:%M:%S"),
                coupon.usage_limit or "",
                coupon.per_user_limit or "",
                round(float(coupon.times_used), 2),
                "Yes" if coupon.is_active else "No",
                coupon.created_at.strftime("%Y-%m-%d %H:%M:%S") if coupon.created_at else "",
                coupon.updated_at.strftime("%Y-%m-%d %H:%M:%S") if coupon.updated_at else ""
            ]
            
            for col_idx, value in enumerate(data, 1):
                cell = sheet.cell(row=row_idx, column=col_idx, value=value)
                # Alternate row colors
                if row_idx % 2 == 0:
                    cell.fill = openpyxl.styles.PatternFill(start_color="F2F2F2", end_color="F2F2F2", fill_type="solid")
        
        # Auto-adjust column widths
        for column in sheet.columns:
            max_length = 0
            column_letter = column[0].column_letter
            for cell in column:
                try:
                    if len(str(cell.value)) > max_length:
                        max_length = len(str(cell.value))
                except:
                    pass
            adjusted_width = min(max_length + 2, 50)
            sheet.column_dimensions[column_letter].width = adjusted_width
        
        # Add Data Validation
        last_row = len(coupons) + 1
        if last_row > 1:
            # 1. Discount Type Dropdown (Column 5/E)
            dv_type = DataValidation(type="list", formula1='"percentage,fixed"', allow_blank=False)
            sheet.add_data_validation(dv_type)
            dv_type.add(f'E2:E{last_row}')

            # 2. Is Active Dropdown (Column 18/R)
            dv_active = DataValidation(type="list", formula1='"Yes,No"', allow_blank=True)
            sheet.add_data_validation(dv_active)
            dv_active.add(f'R2:R{last_row}')

            # 3. Numeric Validations (Columns F, G, H)
            dv_num = DataValidation(type="decimal", operator="greaterThanOrEqual", formula1=0)
            sheet.add_data_validation(dv_num)
            dv_num.add(f'F2:H{last_row}')
        
        # Add summary sheet
        summary_sheet = workbook.create_sheet("Summary")
        
        # Calculate statistics
        total_coupons = len(coupons)
        active_coupons = sum(1 for c in coupons if c.is_active)
        expired_coupons = sum(1 for c in coupons if c.end_date < datetime.now())
        percentage_coupons = sum(1 for c in coupons if c.discount_type.value == "percentage")
        fixed_coupons = sum(1 for c in coupons if c.discount_type.value == "fixed")
        
        summary_data = [
            ["COUPON EXPORT SUMMARY", ""],
            ["", ""],
            ["Export Date", datetime.now().strftime("%Y-%m-%d %H:%M:%S")],
            ["Total Coupons", total_coupons],
            ["Active Coupons", active_coupons],
            ["Inactive Coupons", total_coupons - active_coupons],
            ["Expired Coupons", expired_coupons],
            ["", ""],
            ["DISCOUNT TYPE BREAKDOWN", ""],
            ["Percentage Discounts", percentage_coupons],
            ["Fixed Amount Discounts", fixed_coupons],
            ["", ""],
            ["USAGE STATISTICS", ""],
            ["Total Times Used", sum(c.times_used for c in coupons)],
            ["Average Usage per Coupon", round(sum(c.times_used for c in coupons) / total_coupons, 2) if total_coupons > 0 else 0],
        ]
        
        # Write summary data
        for row_idx, (label, value) in enumerate(summary_data, 1):
            cell_a = summary_sheet.cell(row=row_idx, column=1, value=label)
            cell_b = summary_sheet.cell(row=row_idx, column=2, value=value)
            
            # Format headers
            if "SUMMARY" in label or "BREAKDOWN" in label or "STATISTICS" in label:
                cell_a.font = openpyxl.styles.Font(bold=True, size=14, color="366092")
            elif label and value != "":
                cell_a.font = openpyxl.styles.Font(bold=True)
        
        # Adjust column widths for summary
        summary_sheet.column_dimensions['A'].width = 30
        summary_sheet.column_dimensions['B'].width = 20
        
        # Save to BytesIO
        excel_buffer = io.BytesIO()
        workbook.save(excel_buffer)
        excel_buffer.seek(0)
        
        # Generate filename
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        # status_suffix = "_active" if active_only else "_all"
        filename = f"coupons_export_all_{timestamp}.xlsx"
        
        # Return file as streaming response
        return StreamingResponse(
            io.BytesIO(excel_buffer.read()),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f"attachment; filename={filename}"}
        )
        
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Error exporting coupons: {str(e)}"
        )
        
        
@router.get("/{coupon_id}", response_model=OrderCouponResponse)
async def get_coupon(
    coupon_id: str,
    db: AsyncSession = Depends(get_db),
):
    """Get coupon details by ID"""
    result = await db.execute(
        select(OrderCoupon).where(OrderCoupon.id == coupon_id)
    )
    coupon = result.scalar_one_or_none()
    
    if not coupon:
        raise HTTPException(status_code=404, detail="Coupon not found")
    
    return coupon