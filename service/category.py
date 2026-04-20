from fastapi import APIRouter
from models.category import Category
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

router = APIRouter()

from sqlalchemy.orm import selectinload
from sqlalchemy.exc import IntegrityError


# Create
async def create_category(
    db: AsyncSession,
    name: str,
    parent_id: int = None,
    image_url: str = None,
    icon_url: str = None,
):
    category = Category(
        name=name, parent_id=parent_id, image_url=image_url, icon_url=icon_url
    )

    db.add(category)

    try:
        await db.commit()
        await db.refresh(category)
    except IntegrityError:
        await db.rollback()
        raise ValueError(f"Category with name '{name}' already exists.")

    from service.category import get_category

    category_with_subs = await get_category(db, category.id)
    return category_with_subs


async def build_category_tree(db: AsyncSession, parent_id=None):
    result = await db.execute(select(Category).where(Category.parent_id == parent_id))
    categories = result.scalars().all()

    tree = []
    for cat in categories:
        sub_tree = await build_category_tree(db, cat.id)
        tree.append(
            {
                "id": cat.id,
                "name": cat.name,
                "parent_id": cat.parent_id,
                "image_url": cat.image_url,
                "icon_url": cat.icon_url,
                "subcategories": sub_tree,
            }
        )
    return tree


# Read all
async def get_all_categories(db: AsyncSession):
    return await build_category_tree(db)


# Read one
async def get_category(db: AsyncSession, category_id: int):
    result = await db.execute(
        select(Category)
        .options(selectinload(Category.subcategories))
        .where(Category.id == category_id)
    )
    return result.scalar_one_or_none()


# Update
async def update_category(
    db: AsyncSession,
    category_id: int,
    name=None,
    parent_id=None,
    image_url=None,
    icon_url=None,
):
    category = await get_category(db, category_id)
    if not category:
        return None

    if name:
        category.name = name
    if parent_id is not None:
        category.parent_id = parent_id
    if image_url:
        category.image_url = image_url
    if icon_url:
        category.icon_url = icon_url

    await db.commit()
    await db.refresh(category)
    return category


# Delete
async def delete_category(db: AsyncSession, category_id: int):
    category = await get_category(db, category_id)
    if not category:
        return None

    await db.delete(category)
    await db.commit()
    return category



