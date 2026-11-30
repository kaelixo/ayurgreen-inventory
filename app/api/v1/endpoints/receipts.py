import uuid
from typing import List, Optional
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.core.database import get_db
from app.api.dependencies import get_current_user, require_permission
from app.models.auth import User
from app.models.ledger import StockBalance, StockMovement
from app.schemas.receipt import GRNCreate, GRNOut, StockBalanceOut, StockMovementOut
from app.services.receipt_service import (
    create_grn_draft, post_grn, get_grn_list, GRNLineInput
)

router = APIRouter(prefix="/receipts", tags=["Goods Receipt (Module 10)"])
stock_router = APIRouter(prefix="/stock", tags=["Stock Ledger (Module 09)"])


# ─── GRN Endpoints ────────────────────────────────────────────────────────────

@router.get("", response_model=List[GRNOut])
async def list_grns(
    supplier_id: Optional[uuid.UUID] = Query(None),
    status_filter: Optional[str] = Query(None, alias="status"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """List all Goods Receipt Notes."""
    return await get_grn_list(db, supplier_id=supplier_id, status_filter=status_filter)


@router.post("", response_model=GRNOut, status_code=201)
async def create_grn(
    data: GRNCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("receipts", "create"))
):
    """
    Create a new Goods Receipt Note in DRAFT state.
    Stock does NOT move yet — only the record is created.
    Fill in what was physically received, then POST it.
    """
    lines = [
        GRNLineInput(
            product_id=line.product_id,
            batch_id=line.batch_id,
            received_quantity=line.received_quantity,
            unit_cost=line.unit_cost,
            location=line.location,
            condition=line.condition,
            labels_to_print=line.labels_to_print,
            po_line_id=line.po_line_id
        )
        for line in data.lines
    ]
    return await create_grn_draft(
        db,
        supplier_id=data.supplier_id,
        received_date=data.received_date,
        lines=lines,
        purchase_order_id=data.purchase_order_id,
        notes=data.notes,
        user_id=current_user.id
    )


@router.post("/{grn_id}/post", response_model=GRNOut)
async def post_grn_endpoint(
    grn_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    manager: User = Depends(require_permission("receipts", "post"))
):
    """
    POST a DRAFT GRN — this is the critical action that:
    1. Writes immutable stock movement records
    2. Updates stock balances (with row-level locking)
    3. Updates batch status to ACTIVE
    4. Queues label print jobs in the outbox
    5. Marks GRN as POSTED (irreversible)

    Can only be done ONCE — idempotency key prevents double-posting.
    Only managers can POST (not staff).
    """
    return await post_grn(db, grn_id, manager.id)


# ─── Stock Query Endpoints ────────────────────────────────────────────────────

@stock_router.get("/balances/{product_id}", response_model=List[StockBalanceOut])
async def get_stock_balances(
    product_id: uuid.UUID,
    batch_id: Optional[uuid.UUID] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Get current stock balance for a product.
    Shows balance per batch, condition (AVAILABLE/QUARANTINED/DAMAGED) and location.
    """
    stmt = select(StockBalance).where(StockBalance.product_id == product_id)
    if batch_id:
        stmt = stmt.where(StockBalance.batch_id == batch_id)
    result = await db.execute(stmt)
    return list(result.scalars().all())


@stock_router.get("/movements/{product_id}", response_model=List[StockMovementOut])
async def get_stock_movements(
    product_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Get the full immutable ledger history for a product.
    Shows every stock movement ever posted — receipts, sales, adjustments.
    Positive quantity = stock came IN, Negative = stock went OUT.
    """
    result = await db.execute(
        select(StockMovement)
        .where(StockMovement.product_id == product_id)
        .order_by(StockMovement.posted_at.asc())
    )
    return list(result.scalars().all())
