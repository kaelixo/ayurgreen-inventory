import uuid
from typing import List
from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.core.database import get_db
from app.api.dependencies import get_current_user, require_permission
from app.models.auth import User
from app.models.migration import MigrationImportJob
from app.schemas.migration import (
    MigrationJobCreate,
    MigrationJobOut,
    MigrationStagingRowOut,
    MapRowRequest,
    DryRunResponse,
    PublishOpeningStockRequest
)
from app.services.migration_service import (
    create_migration_job,
    map_staging_row,
    execute_dry_run,
    publish_opening_stock
)

router = APIRouter(prefix="/migration", tags=["Legacy Migration & Opening Stock (Gate E: Module 16)"])

@router.post("/jobs", response_model=MigrationJobOut, status_code=status.HTTP_201_CREATED)
async def upload_migration_job(
    data: MigrationJobCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("products", "create"))
):
    """
    Module 16: Upload legacy staging dataset.
    - File hash check blocks duplicate re-uploads.
    - Profiles rows and detects unmapped products.
    """
    return await create_migration_job(db, data, current_user.id)

@router.get("/jobs", response_model=List[MigrationJobOut])
async def list_migration_jobs(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """List all migration and opening stock jobs."""
    result = await db.execute(select(MigrationImportJob).order_by(MigrationImportJob.created_at.desc()))
    return list(result.scalars().all())

@router.get("/jobs/{job_id}", response_model=MigrationJobOut)
async def get_migration_job(
    job_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Inspect migration job and its staging rows."""
    job = (await db.execute(select(MigrationImportJob).where(MigrationImportJob.id == job_id))).scalar_one_or_none()
    return job

@router.post("/jobs/{job_id}/rows/{row_id}/map", response_model=MigrationStagingRowOut)
async def map_row(
    job_id: uuid.UUID,
    row_id: uuid.UUID,
    data: MapRowRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("products", "create"))
):
    """Map a legacy row to an active canonical product and validated count/cost."""
    return await map_staging_row(db, job_id, row_id, data)

@router.post("/jobs/{job_id}/dry-run", response_model=DryRunResponse)
async def run_dry_run(
    job_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Execute dry run check.
    Returns opening stock total quantity and valuation.
    If unmapped rows or invalid costs exist, can_publish is False.
    """
    return await execute_dry_run(db, job_id)

@router.post("/jobs/{job_id}/publish", response_model=MigrationJobOut)
async def publish_opening_stock_endpoint(
    job_id: uuid.UUID,
    payload: PublishOpeningStockRequest,
    db: AsyncSession = Depends(get_db),
    manager: User = Depends(require_permission("products", "approve"))
):
    """
    Manager approves and publishes opening stock into the ledger.
    - Publication can happen EXACTLY ONCE.
    - Writes immutable OPENING_BALANCE ledger movements.
    - A second publish attempt is strictly blocked.
    """
    return await publish_opening_stock(db, job_id, payload, manager.id)
