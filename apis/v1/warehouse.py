from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from models.product import Product
from models.warehouse import Warehouse, ProductStock
from deps import get_db
from schemas.warehouse import (
    WarehouseBase,
    WarehouseCreate,
    WarehouseStockCreate,
    WarehouseStatusUpdate,
)
from fastapi import Query
from sqlalchemy.orm import selectinload

router = APIRouter()


@router.post("/create-warehouse", status_code=status.HTTP_201_CREATED)
async def create_warehouse(
    warehouse: WarehouseCreate, db: AsyncSession = Depends(get_db)
):
    # Check if warehouse already exists
    existing = await db.execute(
        select(Warehouse).where(Warehouse.name == warehouse.name)
    )
    existing_warehouse = existing.scalar_one_or_none()
    if existing_warehouse:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Warehouse '{warehouse.name}' already exists.",
        )

    # Create warehouse
    new_warehouse = Warehouse(name=warehouse.name, location=warehouse.location)
    db.add(new_warehouse)
    await db.flush()  # Get new_warehouse.id before adding stocks

    # Add initial stock entries if provided
    created_stocks = []
    for stock_data in warehouse.stocks:
        result = await db.execute(
            select(Product).where(Product.id == stock_data.product_id)
        )
        product = result.scalar_one_or_none()

        if product:
            product_stock = ProductStock(
                product_id=product.id,
                warehouse_id=new_warehouse.id,
                quantity=stock_data.quantity,
            )
            db.add(product_stock)
            created_stocks.append(
                {"product_id": product.id, "quantity": stock_data.quantity}
            )
        else:
            created_stocks.append({"status": "fail", "message": "product not found"})

    await db.commit()
    await db.refresh(new_warehouse)

    return {
        "message": "Warehouse created successfully",
        "warehouse": {
            "id": new_warehouse.id,
            "name": new_warehouse.name,
            "location": new_warehouse.location,
        },
        "stocks_added": created_stocks,
    }


@router.post("/update-warehouse-details")
async def update_stock(
    stockdata: WarehouseBase,
    db: AsyncSession = Depends(get_db),
):
    # 1️⃣ Check if product exists
    product_result = await db.execute(
        select(Product).where(Product.id == stockdata.product_id)
    )
    product = product_result.scalar_one_or_none()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")

    # 2️⃣ Check if warehouse exists
    warehouse_result = await db.execute(
        select(Warehouse).where(Warehouse.id == stockdata.warehouse_id)
    )
    warehouse = warehouse_result.scalar_one_or_none()
    if not warehouse:
        raise HTTPException(status_code=404, detail="Warehouse not found")

    # 🔹 Optional: Update warehouse details if provided
    if stockdata.name is not None:
        warehouse.name = stockdata.name
    if stockdata.location is not None:
        warehouse.location = stockdata.location

    # 3️⃣ Check if stock record exists
    stock_result = await db.execute(
        select(ProductStock).where(
            ProductStock.product_id == stockdata.product_id,
            ProductStock.warehouse_id == stockdata.warehouse_id,
        )
    )
    stock = stock_result.scalar_one_or_none()

    # 4️⃣ Update or create stock record
    if stock:
        stock.quantity = stockdata.quantity
    else:
        stock = ProductStock(
            product_id=stockdata.product_id,
            warehouse_id=stockdata.warehouse_id,
            quantity=stockdata.quantity,
        )
        db.add(stock)

    # 5️⃣ Commit all changes
    await db.commit()
    await db.refresh(stock)

    return {
        "message": "Stock updated successfully",
        "data": {
            "product_id": stockdata.product_id,
            "warehouse_id": stockdata.warehouse_id,
            "quantity": stockdata.quantity,
            "warehouse_name": warehouse.name,
            "warehouse_location": warehouse.location,
        },
    }


@router.get("/list-warehouses")
async def list_warehouses(
    db: AsyncSession = Depends(get_db),
    status: str | None = Query(
        "active",
        description="Filter warehouses by status: 'active', 'inactive', or 'all'",
    ),
):
    # Normalize and validate input
    allowed_status = ["active", "inactive", "all"]
    if status.lower() not in allowed_status:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid status filter. Choose from {allowed_status}.",
        )

    # Build query based on status
    query = select(Warehouse).options(
        selectinload(Warehouse.stocks).selectinload(ProductStock.product)
    )

    if status.lower() != "all":
        query = query.where(Warehouse.status == status.lower())

    # Execute query
    result = await db.execute(query)
    warehouses = result.scalars().unique().all()

    # Build response data
    warehouse_data = []
    for warehouse in warehouses:
        stock_items = []
        total_quantity = 0

        for stock in warehouse.stocks:
            stock_items.append(
                {
                    "product_id": stock.product.id,
                    "product_name": stock.product.title,
                    "sku": stock.product.sku,
                    "quantity": stock.quantity,
                }
            )
            total_quantity += stock.quantity

        warehouse_data.append(
            {
                "id": warehouse.id,
                "name": warehouse.name,
                "location": warehouse.location,
                "status": warehouse.status,
                "total_quantity": total_quantity,
                "products": stock_items,
            }
        )

    return {"warehouses": warehouse_data, "count": len(warehouse_data)}


@router.put(
    "/update-status/{warehouse_id}",
    status_code=status.HTTP_200_OK,
)
async def update_warehouse_status(
    warehouse_id: str,
    data: WarehouseStatusUpdate,
    db: AsyncSession = Depends(get_db),
):
    # Validate status input
    if data.status.lower() not in ["active", "inactive"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid status. Allowed values are 'active' or 'inactive'.",
        )

    # Find the warehouse
    result = await db.execute(select(Warehouse).where(Warehouse.id == warehouse_id))
    warehouse = result.scalar_one_or_none()

    if not warehouse:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Warehouse with ID '{warehouse_id}' not found.",
        )

    # Update status
    warehouse.status = data.status.lower()
    await db.commit()
    await db.refresh(warehouse)

    return {
        "id": warehouse.id,
        "name": warehouse.name,
        "status": warehouse.status,
        "message": f"Warehouse status updated to '{warehouse.status}'.",
    }
