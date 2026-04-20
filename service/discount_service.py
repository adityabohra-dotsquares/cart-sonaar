from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, or_, and_
from fastapi import HTTPException
from datetime import datetime
from decimal import Decimal
from typing import List, Dict, Any, Optional

from models.item_promotion import ItemPromotion, DiscountType
from models.order_coupon import OrderCoupon
from models.cart import Cart, CartItem
from models.applied_discount import AppliedDiscount, DiscountAppliedOn
from models.background_task import BackgroundTask
from utils.product_client import get_product_info
from service.coupon_tracker import CouponTrackerService
from tasks import bulk_import_promotions_task, app as celery_app
from utils.gcp_config import upload_bytes_to_gcs
from fastapi.responses import StreamingResponse
import uuid
import openpyxl
import io


class DiscountService:
    def __init__(self, db: AsyncSession):
        self.db = db
    
    async def find_applicable_promotions(
        self, 
        product_id: str, 
        category_id: Optional[str] = None,
        brand_id: Optional[str] = None,
        quantity: int = 1,
        unit_price: Decimal = Decimal("0.00")
    ) -> List[ItemPromotion]:
        # Use naive datetime for comparison with MySQL DATETIME
        now = datetime.now() 
        order_value = quantity * unit_price
        # -------- BASE FILTER ----------
        query = select(ItemPromotion).where(
            ItemPromotion.is_active.is_(True),
            ItemPromotion.is_deleted.is_(False),
            ItemPromotion.start_date <= now,
            ItemPromotion.end_date >= now,
            ItemPromotion.min_quantity <= quantity,
            or_(
                ItemPromotion.min_order_value.is_(None),
                ItemPromotion.min_order_value <= order_value,
            ),
        )
        # print("query", query.)
        # -------- ELIGIBILITY FILTER ----------
        # A promotion matches if:
        #   - its applicable_products list contains this product_id, OR
        #   - its applicable_categories list contains this category_id, OR
        #   - its applicable_brands list contains this brand_id, OR
        #   - all three lists are empty/null  (applies to all products)
        eligibility_conditions = []

        # Matches specific product
        eligibility_conditions.append(
            ItemPromotion.applicable_products.contains(product_id)
        )

        # Matches category
        if category_id:
            eligibility_conditions.append(
                ItemPromotion.applicable_categories.contains(category_id)
            )

        # Matches brand
        if brand_id:
            eligibility_conditions.append(
                ItemPromotion.applicable_brands.contains(brand_id)
            )

        # Applies to all (no restrictions set)
        eligibility_conditions.append(
            and_(
                or_(ItemPromotion.applicable_products.is_(None),   ItemPromotion.applicable_products == []),
                or_(ItemPromotion.applicable_categories.is_(None), ItemPromotion.applicable_categories == []),
                or_(ItemPromotion.applicable_brands.is_(None),     ItemPromotion.applicable_brands == []),
            )
        )

        query = query.where(or_(*eligibility_conditions))

        # -------- ORDERING ----------
        query = query.order_by(
            ItemPromotion.priority.desc(),
            ItemPromotion.discount_value.desc(),
        )

        # -------- EXECUTION ----------
        result = await self.db.execute(query)
        promos = result.scalars().all()
        return promos


    async def get_best_promotion(
        self,
        product_id: str,
        category_id: Optional[str] = None,
        brand_id: Optional[str] = None,
        quantity: int = 1,
        unit_price: Decimal = Decimal("0.00")
    ) -> Optional[Dict[str, Any]]:
        """Get the best applicable promotion for a product"""
        promotions = await self.find_applicable_promotions(
            product_id, category_id, brand_id, quantity, unit_price
        )
        if not promotions:
            return None

        best = promotions[0]  # already sorted by priority

        # -------- APPLY MAX QTY CAP ----------
        if best.max_quantity is not None:
            discountable_qty = min(quantity, best.max_quantity)
        else:
            discountable_qty = quantity

        non_discount_qty = quantity - discountable_qty

        # -------- PER UNIT DISCOUNT ----------
        if best.discount_type == DiscountType.PERCENTAGE:
            discount_per_unit = unit_price * (
                Decimal(str(best.discount_value)) / Decimal("100")
            )
        else:  # FIXED
            discount_per_unit = Decimal(str(best.discount_value))

        # Safety: never exceed price
        if discount_per_unit > unit_price:
            discount_per_unit = unit_price

        # -------- CALCULATE TOTAL ----------
        discounted_part = discount_per_unit * discountable_qty

        total_discount = discounted_part
        final_price = (unit_price * quantity) - total_discount
        discounted_unit_price = final_price / quantity if quantity else unit_price

        return {
            "promotion": best,
            "discount_per_unit": discount_per_unit,
            "discounted_unit_price": discounted_unit_price,
            "total_discount": total_discount,
        }

    async def apply_promotion_to_cart_item(
        self,
        cart_item: CartItem,
        product_data: Dict[str, Any]
    ) -> bool:
        """Apply the best promotion to a cart item"""
        # Get product category and brand from product_data
        category_id = product_data.get("category_id")
        brand_id = product_data.get("brand_id")
        
        # Get unit price safely
        unit_price = Decimal(str(cart_item.unit_price)) if cart_item.unit_price is not None else Decimal("0.00")
        quantity = cart_item.quantity if cart_item.quantity is not None else 1
        
        best_promotion = await self.get_best_promotion(
            product_id=cart_item.product_id,
            category_id=category_id,
            brand_id=brand_id,
            quantity=quantity,
            unit_price=unit_price
        )
        
        if not best_promotion:
            # No promotion applicable
            cart_item.applied_promotion_id = None
            cart_item.applied_promotion_name = None
            cart_item.discount_per_unit = Decimal("0.00")
            cart_item.discounted_unit_price = unit_price
            cart_item.final_price = unit_price * quantity
            cart_item.promotion_discount = Decimal("0.00")
            return False
        
        # Apply promotion
        promotion = best_promotion["promotion"]
        discount_per_unit = best_promotion["discount_per_unit"]
        discounted_unit_price = best_promotion["discounted_unit_price"]
        total_discount = best_promotion["total_discount"]
        
        cart_item.applied_promotion_id = promotion.id
        cart_item.applied_promotion_name = promotion.name
        cart_item.discount_per_unit = discount_per_unit
        cart_item.discounted_unit_price = discounted_unit_price
        cart_item.final_price = (unit_price * quantity) - total_discount
        cart_item.promotion_discount = total_discount
        
        # Record applied discount
        original_price = unit_price * quantity
        
        applied_discount = AppliedDiscount(
            cart_id=cart_item.cart_id,
            applied_on=DiscountAppliedOn.ITEM,
            cart_item_id=cart_item.id,
            promotion_id=promotion.id,
            discount_type=promotion.discount_type.value,
            discount_value=promotion.discount_value,
            discount_amount=total_discount,
            original_price=original_price,
            discounted_price=cart_item.final_price
        )
        self.db.add(applied_discount)
        
        return True
    
    async def apply_promotions_to_cart(self, cart: Cart) -> Dict[str, Any]:
        """Apply promotions to all items in cart + refresh UI stock snapshot"""
        has_promotions = False
        total_item_discount = Decimal("0.00")
        items_total = Decimal("0.00")

        for item in cart.items:
            try:
                product_data = await get_product_info(item.product_id)

                # ---------- PRODUCT ACTIVE / INACTIVE ----------
                item.is_active = True

            except HTTPException as e:
                if e.status_code == 404:
                    item.is_active = False
                    item.final_price = 0
                    item.promotion_discount = 0
                    item.available_stock = 0  # also zero stock if inactive
                    continue
                else:
                    continue

            if not product_data:
                item.is_active = False
                item.available_stock = 0
                continue

            # ---------- STOCK SNAPSHOT REFRESH (DISPLAY ONLY) ----------
            variants = product_data.get("variants") or []

            if item.variant_id and variants:
                variant_match = next(
                    (v for v in variants if str(v.get("id")) == str(item.variant_id)),
                    None,
                )
                if variant_match:
                    item.available_stock = int(variant_match.get("stock", 0) or 0)
                else:
                    item.available_stock = 0
            else:
                item.available_stock = int(product_data.get("stock", 0) or 0)

            # ---------- PRICE SNAPSHOT ----------
            selling_price = Decimal(product_data.get("price")) if product_data.get("price") else Decimal("0.00")
            rrp_price = Decimal(product_data.get("rrp_price")) if product_data.get("rrp_price") else Decimal("0.00")
            cost_price = Decimal(product_data.get("cost_price")) if product_data.get("cost_price") else Decimal("0.00")

            if item.unit_price is None:
                item.unit_price = selling_price

            if item.rrp_price_snapshot is None:
                item.rrp_price_snapshot = rrp_price

            if item.cost_price_snapshot is None:
                item.cost_price_snapshot = cost_price

            # ---------- CALCULATE ORIGINAL ----------
            item.original_price = item.unit_price * item.quantity
            items_total += item.original_price

            # ---------- APPLY PROMOTION ----------
            promotion_applied = await self.apply_promotion_to_cart_item(item, product_data)

            if promotion_applied:
                has_promotions = True
                total_item_discount += item.promotion_discount

        # ---------- CART TOTALS ----------
        subtotal_decimal = items_total - total_item_discount

        shipping_decimal = Decimal(str(cart.shipping)) if cart.shipping is not None else Decimal("0.00")
        tax_decimal = Decimal(str(cart.tax)) if cart.tax is not None else Decimal("0.00")
        coupon_discount_decimal = Decimal(str(cart.coupon_discount)) if cart.coupon_discount is not None else Decimal("0.00")

        total_price_decimal = subtotal_decimal + shipping_decimal + tax_decimal - coupon_discount_decimal

        cart.has_promotions = has_promotions
        cart.items_total = float(items_total)
        cart.items_discount = float(total_item_discount)
        cart.subtotal = float(subtotal_decimal)
        cart.total_price = float(total_price_decimal)

        return {
            "has_promotions": has_promotions,
            "items_total": items_total,
            "items_discount": total_item_discount,
            "subtotal": subtotal_decimal,
            "total_price": total_price_decimal
        }
    
    async def validate_coupon_for_cart(
        self,
        cart: Cart,
        coupon_code: str
    ) -> Dict[str, Any]:
        """Validate if a coupon can be applied to cart"""
        # Check if cart already has promotions
        if cart.has_promotions:
            return {
                "valid": False,
                "message": "Cannot apply coupon. Cart already has item promotions applied",
                "error_code": "PROMOTION_CONFLICT"
            }
        
        # Check if cart already has a coupon
        if cart.has_coupon:
            return {
                "valid": False,
                "message": "Cart already has a coupon applied",
                "error_code": "COUPON_ALREADY_APPLIED"
            }
        
        # Get coupon
        result = await self.db.execute(
            select(OrderCoupon).where(
                OrderCoupon.code == coupon_code.upper(),
                OrderCoupon.is_active == True
            )
        )
        coupon = result.scalar_one_or_none()
        
        if not coupon:
            return {
                "valid": False,
                "message": "Invalid coupon code",
                "error_code": "INVALID_COUPON"
            }
        
        # Check validity
        now = datetime.now()
        if not (coupon.start_date <= now <= coupon.end_date):
            return {
                "valid": False,
                "message": "Coupon is expired or not yet active",
                "error_code": "COUPON_EXPIRED"
            }
        
        # Check usage limits
        if coupon.usage_limit and coupon.times_used >= coupon.usage_limit:
            return {
                "valid": False,
                "message": "Coupon usage limit reached",
                "error_code": "USAGE_LIMIT_REACHED"
            }
        
        # Check minimum order value
        subtotal = cart.subtotal if cart.subtotal is not None else 0.0
        if coupon.min_order_value and subtotal < float(coupon.min_order_value):
            return {
                "valid": False,
                "message": f"Minimum order value of ₹{coupon.min_order_value} required",
                "error_code": "MIN_ORDER_VALUE_NOT_MET"
            }

        # Check item-level eligibility:
        # If the coupon has any applicability restrictions, at least one cart item
        # must match (by product, category, or brand). If no restrictions are set,
        # the coupon applies to the entire order.
        has_restrictions = any([
            coupon.applicable_products,
            coupon.applicable_categories,
            coupon.applicable_brands,
        ])

        if has_restrictions:
            applicable_products   = set(coupon.applicable_products   or [])
            applicable_categories = set(coupon.applicable_categories or [])
            applicable_brands     = set(coupon.applicable_brands     or [])
            excluded_products     = set(coupon.excluded_products      or [])

            eligible_items = [
                item for item in cart.items
                if (
                    (item.product_id not in excluded_products) and
                    (
                        item.product_id in applicable_products or
                        getattr(item, "category_id", None) in applicable_categories or
                        getattr(item, "brand_id", None) in applicable_brands
                    )
                )
            ]

            if not eligible_items:
                return {
                    "valid": False,
                    "message": "Coupon not applicable to cart items",
                    "error_code": "COUPON_NOT_APPLICABLE"
                }
        elif coupon.excluded_products:
            # No inclusion restrictions but some products are excluded — check all items
            excluded_products = set(coupon.excluded_products)
            all_excluded = all(item.product_id in excluded_products for item in cart.items)
            if all_excluded:
                return {
                    "valid": False,
                    "message": "Coupon not applicable to cart items",
                    "error_code": "COUPON_NOT_APPLICABLE"
                }

        # Calculate discount
        discount_amount = coupon.calculate_discount(subtotal)

        return {
            "valid": True,
            "message": "Coupon is valid",
            "coupon": coupon,
            "discount_amount": discount_amount
        }
    
    async def apply_coupon_to_cart(
        self,
        cart: Cart,
        coupon_code: str
    ) -> Dict[str, Any]:
        """Apply coupon to cart"""
        # Validate coupon
        validation = await self.validate_coupon_for_cart(cart, coupon_code)
        
        if not validation["valid"]:
            return validation
        
        coupon = validation["coupon"]
        discount_amount = validation["discount_amount"]
        
        # Get current totals
        subtotal = cart.subtotal if cart.subtotal is not None else 0.0
        shipping = cart.shipping if cart.shipping is not None else 0.0
        tax = cart.tax if cart.tax is not None else 0.0
        
        # Apply coupon to cart
        cart.has_coupon = True
        cart.applied_coupon_code = coupon.code
        cart.coupon_discount = float(discount_amount)
        
        # Update cart total
        cart.total_price = subtotal - float(discount_amount) + shipping + tax
        
        # Increment coupon usage
        coupon.times_used += 1
        self.db.add(coupon)
        
        # Record applied discount
        applied_discount = AppliedDiscount(
            cart_id=cart.id,
            applied_on=DiscountAppliedOn.ORDER,
            coupon_id=coupon.id,
            coupon_code=coupon.code,
            discount_type=coupon.discount_type.value,
            discount_value=coupon.discount_value,
            discount_amount=Decimal(str(discount_amount)),
            original_price=Decimal(str(subtotal)),
            discounted_price=Decimal(str(subtotal - discount_amount))
        )
        self.db.add(applied_discount)
        
        return {
            "success": True,
            "message": "Coupon applied successfully",
            "discount_amount": discount_amount,
            "new_total": cart.total_price,
            "coupon_details": {
                "code": coupon.code,
                "name": coupon.name,
                "discount_type": coupon.discount_type.value,
                "discount_value": coupon.discount_value
            }
        }
    
    async def remove_coupon_from_cart(self, cart: Cart) -> Dict[str, Any]:
        """Remove coupon from cart"""
        if not cart.has_coupon:
            return {
                "success": False,
                "message": "No coupon applied to cart"
            }
        
        # Get the applied coupon discount record
        result = await self.db.execute(
            select(AppliedDiscount).where(
                AppliedDiscount.cart_id == cart.id,
                AppliedDiscount.applied_on == DiscountAppliedOn.ORDER,
                AppliedDiscount.is_active == True
            ).order_by(AppliedDiscount.applied_at.desc())
        )
        applied_discount = result.scalar_one_or_none()
        
        if applied_discount:
            applied_discount.is_active = False
            applied_discount.removed_at = datetime.now()
        
        # Remove coupon from cart
        cart.has_coupon = False
        cart.applied_coupon_code = None
        cart.coupon_discount = 0.0
        
        # Recalculate total
        subtotal = cart.subtotal if cart.subtotal is not None else 0.0
        shipping = cart.shipping if cart.shipping is not None else 0.0
        tax = cart.tax if cart.tax is not None else 0.0
        
        cart.total_price = subtotal + shipping + tax
        
        return {
            "success": True,
            "message": "Coupon removed successfully",
            "new_total": cart.total_price
        }
    
    async def recalculate_cart_totals(self, cart: Cart) -> Dict[str, Any]:
        """Recalculate all cart totals (items, discounts, final total)"""
        items_total = Decimal("0.00")
        items_discount = Decimal("0.00")
        
        for item in cart.items:
            if not getattr(item, "is_active", True):
                continue

            # Safe conversions
            unit_price = Decimal(str(item.unit_price)) if item.unit_price is not None else Decimal("0.00")
            discount_per_unit = Decimal(str(item.discount_per_unit)) if item.discount_per_unit is not None else Decimal("0.00")
            quantity = item.quantity if item.quantity is not None else 0
            
            items_total += unit_price * quantity
            items_discount += discount_per_unit * quantity
        
        # Convert to float for cart storage
        cart.items_total = float(items_total)
        cart.items_discount = float(items_discount)
        cart.subtotal = float(items_total - items_discount)
        
        # Get shipping and tax with defaults
        shipping = float(cart.shipping) if cart.shipping is not None else 0.0
        tax = float(cart.tax) if cart.tax is not None else 0.0
        coupon_discount = float(cart.coupon_discount) if cart.coupon_discount is not None else 0.0
        
        # Apply coupon discount if any
        if cart.has_coupon:
            cart.total_price = cart.subtotal - coupon_discount + shipping + tax
        else:
            cart.total_price = cart.subtotal + shipping + tax
        
        return {
            "items_total": cart.items_total,
            "items_discount": cart.items_discount,
            "subtotal": cart.subtotal,
            "coupon_discount": cart.coupon_discount,
            "total": cart.total_price
        }
    
    async def apply_coupon_to_cart_with_reservation(
        self,
        cart: Cart,
        coupon_code: str
    ) -> Dict[str, Any]:
        """Apply coupon to cart with reservation"""
        # First validate coupon
        validation = await self.validate_coupon_for_cart(cart, coupon_code)
        
        if not validation["valid"]:
            return validation
        
        coupon = validation["coupon"]
        discount_amount = validation["discount_amount"]
        
        # Reserve coupon for cart
        tracker = CouponTrackerService(self.db)
        
        user_id = cart.user_id or f"guest_{cart.session_token}"
        
        try:
            # Get subtotal safely
            subtotal = cart.subtotal if cart.subtotal is not None else 0.0
            
            # Reserve coupon
            coupon_usage = await tracker.reserve_coupon_for_cart(
                coupon_id=coupon.id,
                user_id=user_id,
                cart_id=cart.id,
                base_amount=Decimal(str(subtotal))
            )
            
            # Apply coupon to cart
            cart.has_coupon = True
            cart.applied_coupon_code = coupon.code
            cart.coupon_discount = float(discount_amount)
            cart.coupon_usage_id = coupon_usage.id  
            
            # Get shipping and tax
            shipping = cart.shipping if cart.shipping is not None else 0.0
            tax = cart.tax if cart.tax is not None else 0.0
            
            # Update cart total
            cart.total_price = subtotal - float(discount_amount) + shipping + tax
            
            # Record applied discount
            applied_discount = AppliedDiscount(
                cart_id=cart.id,
                applied_on=DiscountAppliedOn.ORDER,
                coupon_id=coupon.id,
                coupon_code=coupon.code,
                discount_type=coupon.discount_type.value,
                discount_value=coupon.discount_value,
                discount_amount=Decimal(str(discount_amount)),
                original_price=Decimal(str(subtotal)),
                discounted_price=Decimal(str(subtotal - discount_amount)),
                coupon_usage_id=coupon_usage.id
            )
            self.db.add(applied_discount)
            
            return {
                "success": True,
                "message": "Coupon applied successfully",
                "discount_amount": discount_amount,
                "new_total": cart.total_price,
                "coupon_details": {
                    "code": coupon.code,
                    "name": coupon.name,
                    "discount_type": coupon.discount_type.value,
                    "discount_value": coupon.discount_value
                },
                "coupon_usage_id": coupon_usage.id,
                "reserved_until": coupon_usage.reserved_until
            }
            
        except Exception as e:
            return {
                "success": False,
                "message": f"Failed to reserve coupon: {str(e)}"
            }


def download_template():
    from openpyxl.worksheet.datavalidation import DataValidation
    # Create Excel workbook with multiple sheets
    workbook = openpyxl.Workbook()
    
    # Main template sheet
    sheet = workbook.active
    sheet.title = "Promotion Template"
    
    # Define headers with required field markers
    headers = [
        "name*", "description", "discount_type*", "discount_value*",
        "applicable_products", "applicable_categories", "applicable_brands",
        "min_quantity", "max_quantity", "min_order_value",
        "start_date*", "end_date*", "usage_limit", "per_user_limit",
        "priority", "is_active"
    ]

    for col, header in enumerate(headers, 1):
        cell = sheet.cell(row=1, column=col, value=header)
        if "*" in header:
            cell.font = openpyxl.styles.Font(bold=True)

    # Add data validation macro for discount_type* (column C)
    dv = DataValidation(type="list", formula1='"percentage,fixed"', allow_blank=False)
    dv.error = 'Invalid discount type. Please select either percentage or fixed.'
    dv.errorTitle = 'Invalid Entry'
    dv.prompt = 'Please select from the list'
    dv.promptTitle = 'Select Discount Type'
    sheet.add_data_validation(dv)
    dv.add('C2:C1000')

    # Add data validation macro for dates (columns K and L) to support date picker
    dv_start = DataValidation(type="date", operator="greaterThanOrEqual", formula1="DATE(2000,1,1)", allow_blank=False)
    dv_start.error = 'Please enter a valid date.'
    dv_start.errorTitle = 'Invalid Date'
    dv_start.prompt = 'Select or enter a date (YYYY-MM-DDTHH:MM:SS)'
    dv_start.promptTitle = 'Start Date'
    sheet.add_data_validation(dv_start)
    dv_start.add('K2:K1000')

    # dv_end logic: End date > Start date (which is column K)
    dv_end = DataValidation(type="date", operator="greaterThan", formula1="K2", allow_blank=False)
    dv_end.error = 'End date must be a valid date after the start date.'
    dv_end.errorTitle = 'Invalid End Date'
    dv_end.prompt = 'Select or enter a date after Start Date'
    dv_end.promptTitle = 'End Date'
    sheet.add_data_validation(dv_end)
    dv_end.add('L2:L1000')

    # Format columns for ISO date display so date picker correctly formats them
    for row in range(2, 1001):
        sheet.cell(row=row, column=11).number_format = 'yyyy-mm-dd"T"hh:mm:ss'
        sheet.cell(row=row, column=12).number_format = 'yyyy-mm-dd"T"hh:mm:ss'

    # Add data validation macro for is_active (column P)
    dv_active = DataValidation(type="list", formula1='"TRUE,FALSE"', allow_blank=True)
    dv_active.error = 'Please select TRUE or FALSE.'
    dv_active.errorTitle = 'Invalid Entry'
    dv_active.prompt = 'Select TRUE or FALSE'
    dv_active.promptTitle = 'Is Active Status'
    sheet.add_data_validation(dv_active)
    dv_active.add('P2:P1000')

    # Add data validation macro for usage_limit and per_user_limit (columns M and N)
    dv_limit = DataValidation(type="whole", operator="greaterThan", formula1=0, allow_blank=True)
    dv_limit.error = 'Limit must be a positive whole number.'
    dv_limit.errorTitle = 'Invalid Limit'
    dv_limit.prompt = 'Enter a positive whole number'
    dv_limit.promptTitle = 'Usage Limit'
    sheet.add_data_validation(dv_limit)
    dv_limit.add('M2:N1000')

    # Add validation for discount_value (Column D: decimal >= 0)
    dv_discount_value = DataValidation(type="decimal", operator="greaterThanOrEqual", formula1=0.0, allow_blank=False)
    dv_discount_value.error = 'Discount value must be a positive number.'
    dv_discount_value.errorTitle = 'Invalid Value'
    sheet.add_data_validation(dv_discount_value)
    dv_discount_value.add('D2:D1000')

    # Add validation for min_quantity and max_quantity (Columns H and I: whole >= 1)
    dv_qty = DataValidation(type="whole", operator="greaterThanOrEqual", formula1=1, allow_blank=True)
    dv_qty.error = 'Quantity must be 1 or greater.'
    dv_qty.errorTitle = 'Invalid Quantity'
    sheet.add_data_validation(dv_qty)
    dv_qty.add('H2:I1000')

    # Add validation for min_order_value (Column J: decimal >= 0)
    dv_min_order = DataValidation(type="decimal", operator="greaterThanOrEqual", formula1=0.0, allow_blank=True)
    dv_min_order.error = 'Minimum order value must be 0 or greater.'
    dv_min_order.errorTitle = 'Invalid Order Value'
    sheet.add_data_validation(dv_min_order)
    dv_min_order.add('J2:J1000')

    # Add validation for priority (Column O: whole >= 1)
    dv_priority = DataValidation(type="whole", operator="greaterThanOrEqual", formula1=1, allow_blank=True)
    dv_priority.error = 'Priority must be a whole number (1 or greater).'
    dv_priority.errorTitle = 'Invalid Priority'
    sheet.add_data_validation(dv_priority)
    dv_priority.add('O2:O1000')

    # Add sample data
    sample_data = [
        [
            "Summer Sale 20%", "20% off on summer collection", "percentage", 20,
            "", "cat_123,cat_456", "",
            1, 10, 100.00,
            "2024-06-01T00:00:00", "2024-08-31T23:59:59", 1000, 1, 1, True
        ],
        [
            "Brand Discount ₹10", "₹10 off on electronics brand", "fixed", 10,
            "", "", "brand_456",
            2, None, 50.00,
            "2024-07-01T00:00:00", "2024-07-31T23:59:59", None, 2, 2, True
        ],
        [
            "Product Promo 15%", "15% off on specific products", "percentage", 15,
            "prod_1,prod_2,prod_3", "", "",
            1, None, None,
            "2024-08-01T00:00:00", "2024-08-31T23:59:59", 500, 1, 1, True
        ],
    ]

    # for row_idx, row_data in enumerate(sample_data, 2):
    #     for col_idx, value in enumerate(row_data, 1):
    #         sheet.cell(row=row_idx, column=col_idx, value=value)

    # Create Instructions sheet
    instructions_sheet = workbook.create_sheet("Instructions")
    instructions = [
        "PROMOTION TEMPLATE INSTRUCTIONS",
        "",
        "Template Information:",
        "• Required fields are marked with asterisk (*)",
        "• Sample data is included for reference",
        "• Dates must be in ISO format (YYYY-MM-DDTHH:MM:SS)",
        "",
        "FIELD DESCRIPTIONS:",
        "",
        "name* - Unique promotion name",
        "description - Optional promotion description",
        "discount_type* - 'percentage' or 'fixed'",
        "discount_value* - Discount amount (% for percentage, currency for fixed)",
        "applicable_products - Comma-separated product IDs (leave empty for all)",
        "applicable_categories - Comma-separated category IDs (leave empty for all)",
        "applicable_brands - Comma-separated brand IDs (leave empty for all)",
        "min_quantity - Minimum quantity required (default: 1)",
        "max_quantity - Maximum quantity allowed (optional)",
        "min_order_value - Minimum order value required (optional)",
        "start_date* - Promotion start date in ISO format",
        "end_date* - Promotion end date in ISO format",
        "usage_limit - Total usage limit across all users (optional)",
        "per_user_limit - Usage limit per user (optional)",
        "priority - Promotion priority (higher = applied first, default: 1)",
        "is_active - true/false (default: true)",
        "",
        "ELIGIBILITY RULES:",
        "• Leave applicable_products, applicable_categories, applicable_brands all empty → applies to ALL products",
        "• Fill one or more lists → promotion applies only to items matching any of those lists",
        "",
        "VALIDATION RULES:",
        "• Percentage discounts cannot exceed 100%",
        "• Start date must be before end date",
        "• Dates must be in ISO format: YYYY-MM-DDTHH:MM:SS"
    ]
    
    for row_idx, instruction in enumerate(instructions, 1):
        cell = instructions_sheet.cell(row=row_idx, column=1, value=instruction)
        if row_idx == 1 or instruction.startswith(("FIELD DESCRIPTIONS:", "VALIDATION RULES:")):
            cell.font = openpyxl.styles.Font(bold=True)
    
    # Save to BytesIO
    excel_buffer = io.BytesIO()
    workbook.save(excel_buffer)
    excel_buffer.seek(0)
    
    return StreamingResponse(
        io.BytesIO(excel_buffer.read()),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=promotion_template.xlsx"}
    )



async def bulk_import(file, db, current_user):
    # Validate file type
    if not file.filename.endswith(('.xlsx', '.xls')):
        raise HTTPException(
            status_code=400,
            detail="Only Excel files (.xlsx, .xls) are allowed"
        )
    
    try:
        # Read file contents
        content = await file.read()
        
        # ── 1. Upload to GCS ───────────────────────────────────────────────
        job_id = str(uuid.uuid4())
        gcs_blob_path = f"imports/{job_id}.xlsx"
        
        gcs_url = upload_bytes_to_gcs(
            file_bytes=content,
            blob_path=gcs_blob_path,
            content_type=file.content_type
        )
        
        # ── 2. Create Background Task Record ───────────────────────────────
        user_id = str(current_user.get("user_id"))
        bg_task = BackgroundTask(
            id=job_id,
            task_type="BULK_ITEM_PROMOTION_IMPORT",
            status="PENDING",
            file_url=gcs_url,
            added_by=user_id
        )
        db.add(bg_task)
        await db.commit()
        await db.refresh(bg_task)
        
        # ── 3. Enqueue Celery Task ──────────────────────────────────────────
        task = bulk_import_promotions_task.delay(
            gcs_blob_path=gcs_url,
            user_id=user_id,
            db_task_id=bg_task.id
        )
        
        # Update record with Celery task_id
        bg_task.task_id = task.id
        await db.commit()
        
        return {
            "job_id": bg_task.id,
            "celery_task_id": task.id,
            "status": "PENDING",
            "message": "Bulk import has been queued. Please use the status endpoint to check progress.",
            "gcs_path": gcs_blob_path
        }

    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to initiate bulk import: {str(e)}"
        )