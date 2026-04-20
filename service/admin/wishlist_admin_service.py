from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, distinct
from models.wishlist import Wishlist, WishlistItem


# SUMMARY
async def get_wishlist_summary(db: AsyncSession):

    total_wishlists = (await db.execute(
        select(func.count(Wishlist.id))
    )).scalar() or 0

    user_wishlists = (await db.execute(
        select(func.count(Wishlist.id)).where(Wishlist.user_id.is_not(None))
    )).scalar() or 0

    guest_wishlists = (await db.execute(
        select(func.count(Wishlist.id)).where(Wishlist.user_id.is_(None))
    )).scalar() or 0

    total_items = (await db.execute(
        select(func.count(WishlistItem.id))
    )).scalar() or 0

    unique_products = (await db.execute(
        select(func.count(distinct(WishlistItem.product_id))).where(
            WishlistItem.product_id.is_not(None)
        )
    )).scalar() or 0

    out_of_stock = (await db.execute(
        select(func.count(WishlistItem.id)).where(
            WishlistItem.available_stock.is_not(None),
            WishlistItem.available_stock <= 0,
            WishlistItem.is_active.is_(True)
        )
    )).scalar() or 0

    top_query = (
        select(
            WishlistItem.product_id,
            func.count(WishlistItem.id).label("count")
        )
        .where(WishlistItem.product_id.is_not(None))
        .group_by(WishlistItem.product_id)
        .order_by(func.count(WishlistItem.id).desc())
        .limit(10)
    )

    rows = (await db.execute(top_query)).all()

    top_products = [
        {"product_id": r.product_id, "count": r.count}
        for r in rows
    ]

    return {
        "total_wishlists": total_wishlists,
        "user_wishlists": user_wishlists,
        "guest_wishlists": guest_wishlists,
        "total_items_saved": total_items,
        "unique_products_wished": unique_products,
        "out_of_stock_items": out_of_stock,
        "top_products": top_products,
    }


# SEARCH / EXPLORER
async def search_wishlists(
    db: AsyncSession,
    user_id: str | None,
    session_id: str | None,
    product_id: str | None,
    only_active: bool | None,
    page: int = 1,
    limit: int = 20,
):

    if limit > 100:
        limit = 100
    if page <= 0:
        page = 1

    query = select(Wishlist)

    if user_id:
        query = query.where(Wishlist.user_id == user_id)

    if session_id:
        query = query.where(Wishlist.session_id == session_id)

    if product_id:
        query = query.join(Wishlist.items).where(
            WishlistItem.product_id == product_id
        )

    count_query = select(func.count()).select_from(query.subquery())
    total = (await db.execute(count_query)).scalar() or 0

    offset = (page - 1) * limit
    rows = (await db.execute(
        query.order_by(Wishlist.created_at.desc()).offset(offset).limit(limit)
    )).scalars().all()

    wishlists = []

    for w in rows:
        items_query = select(WishlistItem).where(WishlistItem.wishlist_id == w.id)

        if only_active is True:
            items_query = items_query.where(WishlistItem.is_active.is_(True))
        elif only_active is False:
            items_query = items_query.where(WishlistItem.is_active.is_(False))

        items = (await db.execute(items_query)).scalars().all()
        item_list = [
            {
                "id": i.id,
                "product_id": i.product_id,
                "variant_id": i.variant_id,
                "product_name": i.product_name,
                "price": float(i.price) if i.price else None,
                "available_stock": i.available_stock,
                "is_active": i.is_active,
                "created_at": i.created_at,
                "updated_at": i.updated_at,
            }
            for i in items
        ]
        
        wishlists.append({
            "wishlist_id": w.id,
            "user_id": w.user_id,
            "session_id": w.session_id,
            "created_at": w.created_at,
            "total_items": len(item_list),
            "items": item_list,
        })

    return {
        "total": total,
        "page": page,
        "limit": limit,
        "wishlists": wishlists,
    }
