import uuid
from typing import List
from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.core.database import get_db
from app.api.dependencies import get_current_user, require_permission
from app.models.auth import User
from app.models.batch import Batch, PriceVersion, BarcodeMap
from app.schemas.batch import (
    BatchCreate, BatchOut,
    PriceVersionCreate, PriceVersionOut,
    BarcodeCreateRequest, BarcodeResolveRequest, BarcodeResolveResponse, BarcodeMapOut
)
from app.services.batch_service import (
    create_batch, create_price_version, approve_price_version,
    register_barcode, resolve_barcode
)

router = APIRouter(prefix="/batches", tags=["Batches & Prices (Module 07)"])
barcode_router = APIRouter(prefix="/barcodes", tags=["Barcode Resolution (Module 08)"])

# ─── Batch Endpoints ──────────────────────────────────────────────────────────

@router.post("", response_model=BatchOut, status_code=201)
async def create_new_batch(
    data: BatchCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("receipts", "create"))
):
    """
    Create a new batch for a product.
    Each batch = one physical shipment with its own expiry and pricing.
    """
    return await create_batch(db, data, current_user.id)

@router.get("/product/{product_id}", response_model=List[BatchOut])
async def list_batches_for_product(
    product_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """List all batches for a specific product."""
    result = await db.execute(
        select(Batch).where(Batch.product_id == product_id).order_by(Batch.created_at.desc())
    )
    return list(result.scalars().all())

# ─── Price Version Endpoints ──────────────────────────────────────────────────

@router.post("/prices", response_model=PriceVersionOut, status_code=201)
async def add_price_version(
    data: PriceVersionCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("prices", "create"))
):
    """
    Add a price version to a batch.
    Selling price cannot exceed MRP.
    New price starts as DRAFT — needs manager approval to become active.
    """
    return await create_price_version(db, data, current_user.id)

@router.post("/prices/{price_id}/approve", response_model=PriceVersionOut)
async def approve_price(
    price_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    manager: User = Depends(require_permission("prices", "approve"))
):
    """
    Approve a DRAFT price version.
    Billing Reader CANNOT do this — only Manager/Purchase Manager.
    Previous approved price is automatically superseded.
    """
    return await approve_price_version(db, price_id, manager.id)

# ─── Barcode Endpoints ────────────────────────────────────────────────────────

@barcode_router.post("/register", response_model=BarcodeMapOut, status_code=201)
async def register_new_barcode(
    data: BarcodeCreateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("receipts", "create"))
):
    """
    Register a barcode string.
    IMPORTANT: Barcodes are always stored as strings — leading zeros are preserved.
    e.g. "0012345" is NOT the same as "12345".
    """
    return await register_barcode(db, data, current_user.id)

@barcode_router.post("/resolve", response_model=BarcodeResolveResponse)
async def resolve_scanned_barcode(
    payload: BarcodeResolveRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Resolve a scanned barcode to a product and batch.

    Returns one of 4 statuses:
    - RESOLVED → go ahead with the operation
    - BATCH_SELECTION_REQUIRED → show batch picker to user
    - CONFLICT → data problem, escalate to manager
    - UNKNOWN → barcode not registered
    """
    return await resolve_barcode(db, payload)
