from fastapi import APIRouter, Depends, Query, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, delete
from typing import Optional

from models.background_task import BackgroundTask
from deps import get_db

router = APIRouter()

@router.get("/list-background-tasks")
async def list_background_tasks(
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
):
    """
    List background tasks with pagination.
    """
    offset = (page - 1) * limit

    # Total count
    total_stmt = select(func.count(BackgroundTask.id))
    total = await db.scalar(total_stmt)

    # Fetch data
    stmt = (
        select(
            BackgroundTask.id,
            BackgroundTask.task_id,
            BackgroundTask.task_type,
            BackgroundTask.task_info,
            BackgroundTask.status,
            BackgroundTask.file_url,
            BackgroundTask.created_at,
            BackgroundTask.updated_at,
            BackgroundTask.added_by,
            BackgroundTask.updated_by
        )
        .order_by(BackgroundTask.created_at.desc())
        .offset(offset)
        .limit(limit)
    )

    result = await db.execute(stmt)
    tasks = result.mappings().all()

    return {
        "page": page,
        "limit": limit,
        "total": total,
        "pages": (total + limit - 1) // limit,
        "data": tasks,
    }

@router.get("/details-background-tasks/{task_id}")
async def get_background_task_details(
    task_id: str,
    db: AsyncSession = Depends(get_db),
):
    """
    Get detailed status of a specific background task.
    """
    stmt = select(BackgroundTask).where(BackgroundTask.id == task_id)
    result = await db.execute(stmt)

    task = result.scalar_one_or_none()
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")

    return task


@router.delete("/delete-background-task/{task_id}")
async def delete_background_task(
    task_id: str,
    db: AsyncSession = Depends(get_db),
):
    """
    Delete a specific background task by ID.
    """
    stmt = select(BackgroundTask).where(BackgroundTask.id == task_id)
    result = await db.execute(stmt)

    task = result.scalar_one_or_none()
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")

    await db.delete(task)
    await db.commit()

    return {"message": "Background task deleted successfully"}


@router.delete("/delete-background-task/status/{status}")
async def delete_background_tasks_by_status(
    status: str,
    db: AsyncSession = Depends(get_db),
):
    """
    Delete multiple background tasks by status.
    """
    stmt = delete(BackgroundTask).where(BackgroundTask.status == status)
    result = await db.execute(stmt)
    await db.commit()

    if result.rowcount == 0:
        raise HTTPException(status_code=404, detail=f"No tasks found with status: {status}")

    return {"message": f"Successfully deleted {result.rowcount} background tasks with status: {status}"}
