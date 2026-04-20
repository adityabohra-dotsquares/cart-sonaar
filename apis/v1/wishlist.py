# routes/wishlist.py

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from typing import List
from fastapi import Request, Response
from deps import get_db
from models.wishlist import Wishlist, WishlistItem
from schemas.wishlist import WishlistCreate, WishlistOut
from service.cart import get_or_create_wishlist_token
from utils.product_client import get_product_info
from service.cart import select_images
from JWTMiddleware import get_current_user
from fastapi import Query


router = APIRouter()


@router.post(
    "/create-wishlist", response_model=WishlistOut, status_code=status.HTTP_201_CREATED
)
async def add_to_wishlist(
    request: Request,
    response: Response,
    item: WishlistCreate,
    db: AsyncSession = Depends(get_db),
    user: dict | None = Depends(get_current_user),
):
    user_id: str | None = None
    session_token: str | None = None

    if user:
        user_id = user.get("user_id")

    if not user_id:
        session_token = get_or_create_wishlist_token(request, response)

    if not user_id and not session_token:
        raise HTTPException(status_code=400, detail="user_id or session required")

    # ---------- Get/Create Wishlist ----------
    if user_id:
        stmt = select(Wishlist).where(Wishlist.user_id == user_id)
    else:
        stmt = select(Wishlist).where(Wishlist.session_id == session_token)

    result = await db.execute(stmt)
    wishlist = result.scalar_one_or_none()

    if not wishlist:
        wishlist = Wishlist(user_id=user_id, session_id=session_token)
        db.add(wishlist)
        await db.commit()
        await db.refresh(wishlist)

    # ---------- Fetch product ----------
    product_data = await get_product_info(item.product_id)
    if not product_data:
        raise HTTPException(status_code=404, detail="Product not found")

    variants = product_data.get("variants") or []
    base_price = float(product_data.get("price") or 0)
    base_cost_price = float(product_data.get("rrp_price") or 0)
    product_name = product_data.get("title")
    variant_id = item.variant_id

    product_sku = product_data.get("sku")
    product_unique_code = product_data.get("unique_code")
    variant_data = None
    variant_attributes = []

    # ---------- Variant logic ----------
    if variants:
        if not variant_id:
            raise HTTPException(
                status_code=400,
                detail="Variant selection required for this product.",
            )

        variant_data = next((v for v in variants if v["id"] == variant_id), None)
        if not variant_data:
            raise HTTPException(
                status_code=404,
                detail="Selected variant does not belong to this product.",
            )

        attrs = variant_data.get("attributes") or []
        variant_attributes = [{"name": a["name"], "value": a["value"]} for a in attrs]

        if attrs:
            attrs_str = ", ".join(f"{a['name']}: {a['value']}" for a in attrs)
            product_name = f"{product_name} ({attrs_str})"

        unit_price = float(variant_data.get("price") or base_price)
        variant_cost = float(variant_data.get("rrp_price") or 0)
        unit_cost_price = variant_cost if variant_cost > 0 else base_cost_price

        # ---- STOCK SNAPSHOT ----
        available_stock = int(variant_data.get("stock", 0))

        variant_sku = variant_data.get("sku")
        variant_unique_code = variant_data.get("unique_code")

    else:
        variant_id = None
        unit_price = base_price
        unit_cost_price = base_cost_price

        # ---- STOCK SNAPSHOT ----
        available_stock = int(product_data.get("stock", 0))

        variant_sku = product_sku
        variant_unique_code = product_unique_code

    # final snapshot values
    final_sku = variant_sku or product_sku
    final_unique_code = variant_unique_code or product_unique_code

    # ---------- Prevent duplicate ----------
    dup_query = select(WishlistItem).where(
        WishlistItem.wishlist_id == wishlist.id,
        WishlistItem.product_id == item.product_id,
        WishlistItem.variant_id == variant_id,
    )
    dup_result = await db.execute(dup_query)
    existing_item = dup_result.scalar_one_or_none()

    if existing_item:
        raise HTTPException(status_code=400, detail="Already in wishlist")

    # ---------- Create item ----------
    images = select_images(product_data, variant_data)

    wishlist_item = WishlistItem(
        wishlist_id=wishlist.id,
        product_id=item.product_id,
        variant_id=variant_id,
        price=unit_price,
        cost_price=unit_cost_price,
        variant_attributes=variant_attributes,
        images=images,
        product_name=product_name,
        available_stock=available_stock,
        is_active=True,
        sku=final_sku,
        unique_code=final_unique_code,
    )

    db.add(wishlist_item)
    await db.commit()
    await db.refresh(wishlist_item)
    await db.refresh(wishlist)

    return wishlist


@router.get("/get-wishlist", response_model=List[WishlistOut])
async def get_wishlist(
    request: Request,
    response: Response,
    user: dict | None = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    sort_dir: str = Query("desc"),
):
    user_id: str | None = None
    session_token: str | None = None

    if user:
        user_id = user.get("user_id")

    if not user_id:
        session_token = get_or_create_wishlist_token(request, response)

    if not user_id and not session_token:
        raise HTTPException(status_code=400, detail="user_id or session_id required")

    if user_id:
        query = select(Wishlist).where(Wishlist.user_id == user_id)
    else:
        query = select(Wishlist).where(Wishlist.session_id == session_token)

    created_col = Wishlist.created_at
    if sort_dir == "asc":
        query = query.order_by(created_col.asc())
    else:
        query = query.order_by(created_col.desc())

    result = await db.execute(query)
    wishlists = result.scalars().all()

    # ---------- STOCK + ACTIVE REFRESH ----------
    for wishlist in wishlists:
        for item in wishlist.items:
            try:
                product_data = await get_product_info(item.product_id)

                # product exists → mark active
                if not getattr(item, "is_active", True):
                    print(f" Wishlist product revived → {item.product_id}")

                item.is_active = True

            except HTTPException as e:
                if e.status_code == 404:
                    if getattr(item, "is_active", True):
                        print(f"Wishlist product inactive → {item.product_id}")

                    item.is_active = False
                    item.available_stock = 0
                    continue
                else:
                    print("wishlist product error:", str(e))
                    item.available_stock = 0
                    continue

            if not product_data:
                item.is_active = False
                item.available_stock = 0
                continue

            # ----- STOCK REFRESH -----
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
    await db.commit()
    return wishlists


# ➤ Remove item
@router.delete("/delete-wishlist")
async def remove_from_wishlist(
    product_id: str,
    request: Request,
    response: Response,
    user: dict | None = Depends(get_current_user),
    variant_id: str | None = None,
    db: AsyncSession = Depends(get_db),
):
    # Determine session token if no user_id
    user_id: str | None = None
    session_token: str | None = None

    if user:
        user_id = user.get("user_id")

    if not user_id:
        session_token = get_or_create_wishlist_token(request, response)

    if not user_id and not session_token:
        raise HTTPException(status_code=400, detail="user_id or session_id required")

    if user_id:
        wishlist_query = select(Wishlist).where(Wishlist.user_id == user_id)
    else:
        wishlist_query = select(Wishlist).where(Wishlist.session_id == session_token)

    wishlist_result = await db.execute(wishlist_query)
    wishlist = wishlist_result.scalar_one_or_none()

    if not wishlist:
        raise HTTPException(
            status_code=404,
            detail="Wishlist not found,Please add item to wishlist",
        )

    if variant_id:
        item_query = select(WishlistItem).where(
            WishlistItem.wishlist_id == wishlist.id,
            WishlistItem.product_id == product_id,
            WishlistItem.variant_id == variant_id,
        )
    else:
        item_query = select(WishlistItem).where(
            WishlistItem.wishlist_id == wishlist.id,
            WishlistItem.product_id == product_id,
            WishlistItem.variant_id.is_(None),
        )

    item_result = await db.execute(item_query)
    item = item_result.scalar_one_or_none()

    if not item:
        raise HTTPException(
            status_code=404,
            detail="item not found,Please add item to wishlist",
        )

    await db.delete(item)
    await db.commit()

    return {"message": "Removed"}
