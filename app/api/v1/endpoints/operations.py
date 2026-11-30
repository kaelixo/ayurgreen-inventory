import uuid
from typing import List
from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.core.database import get_db
from app.api.dependencies import get_current_user, require_permission
from app.models.auth import User
from app.models.operations import DeviceProfile, PrintJob
from app.schemas.operations import (
    BranchSettingUpdate,
    BranchSettingOut,
    InventoryPolicyUpdate,
    InventoryPolicyOut,
    DeviceProfileCreate,
    DeviceProfileOut,
    DeviceTestRequest,
    PrintJobCreate,
    PrintJobOut,
    PrintJobStatusUpdate,
    RestoreDrillRequest,
    RestoreDrillResponse,
    CutoverChecklistResponse
)
from app.services.operations_service import (
    get_or_create_branch_settings,
    update_branch_settings,
    get_or_create_inventory_policy,
    update_inventory_policy,
    register_device,
    test_device_hardware,
    create_print_job,
    update_print_job_status,
    execute_restore_drill,
    evaluate_cutover_checklist
)

router = APIRouter(prefix="/operations", tags=["Operations, Hardware & Cutover (Gate G: Module 20)"])

# ─── Settings & Policies ─────────────────────────────────────────────────────

@router.get("/settings", response_model=BranchSettingOut)
async def read_settings(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """View current branch settings (Asia/Kolkata timezone, cutoff policy)."""
    return await get_or_create_branch_settings(db)

@router.patch("/settings", response_model=BranchSettingOut)
async def edit_settings(
    data: BranchSettingUpdate,
    db: AsyncSession = Depends(get_db),
    manager: User = Depends(require_permission("categories", "approve"))
):
    """Update branch settings (Manager only)."""
    return await update_branch_settings(db, data, manager.id)

@router.get("/policy", response_model=InventoryPolicyOut)
async def read_policy(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """View inventory controls (negative-stock block, approvals, alert windows)."""
    return await get_or_create_inventory_policy(db)

@router.patch("/policy", response_model=InventoryPolicyOut)
async def edit_policy(
    data: InventoryPolicyUpdate,
    db: AsyncSession = Depends(get_db),
    manager: User = Depends(require_permission("categories", "approve"))
):
    """Update inventory policy with tracked version (Manager only)."""
    return await update_inventory_policy(db, data, manager.id)

# ─── Hardware Profiles & Testing ─────────────────────────────────────────────

@router.post("/devices", response_model=DeviceProfileOut, status_code=status.HTTP_201_CREATED)
async def add_device_profile(
    data: DeviceProfileCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("products", "create"))
):
    """Register counter workstation scanner or label printer."""
    return await register_device(db, data)

@router.get("/devices", response_model=List[DeviceProfileOut])
async def list_device_profiles(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """List all registered workstation hardware profiles."""
    result = await db.execute(select(DeviceProfile))
    return list(result.scalars().all())

@router.post("/devices/{device_id}/test", response_model=DeviceProfileOut)
async def run_hardware_test(
    device_id: uuid.UUID,
    data: DeviceTestRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Run hardware verification test on workstation device."""
    return await test_device_hardware(db, device_id, data, current_user.id)

# ─── Physical Print Jobs ─────────────────────────────────────────────────────

@router.post("/print-jobs", response_model=PrintJobOut, status_code=201)
async def enqueue_new_print_job(
    data: PrintJobCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Generate barcode label print job for 50x25 mm media.
    Printing never changes stock balances.
    """
    return await create_print_job(db, data, current_user.id)

@router.get("/print-jobs", response_model=List[PrintJobOut])
async def list_print_jobs(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """List queued/executed physical print jobs."""
    result = await db.execute(select(PrintJob).order_by(PrintJob.created_at.desc()))
    return list(result.scalars().all())

@router.patch("/print-jobs/{job_id}/status", response_model=PrintJobOut)
async def update_print_status(
    job_id: uuid.UUID,
    data: PrintJobStatusUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Workstation printer bridge updates job status to PRINTED or FAILED."""
    return await update_print_job_status(db, job_id, data)

# ─── Disaster Recovery & Cutover Checklist ───────────────────────────────────

@router.post("/restore-drill", response_model=RestoreDrillResponse)
async def run_disaster_recovery_drill(
    data: RestoreDrillRequest,
    db: AsyncSession = Depends(get_db),
    manager: User = Depends(require_permission("categories", "approve"))
):
    """
    Run simulated database restore & ledger integrity verification drill.
    Computes cryptographic checksum of balances and movement history.
    """
    return await execute_restore_drill(db, data, manager.id)

@router.get("/cutover-checklist", response_model=CutoverChecklistResponse)
async def inspect_cutover_checklist(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Evaluate production readiness definition of done across Gates A through G.
    """
    return await evaluate_cutover_checklist(db)
