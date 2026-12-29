from decimal import Decimal
import uuid
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Body, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import func, select

from app.core.database import get_db
from app.api.dependencies import get_current_user, require_permission
from app.models.audit import AuditHistory
from app.models.auth import User
from app.models.batch import Batch
from app.models.ledger import StockBalance, StockMovement
from app.models.receipt import GoodsReceiptNote
from app.schemas.receipt import GRNCreate, GRNOut, StockBalanceOut, StockMovementOut
from app.services.ledger_service import post_stock_movement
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


@router.patch("/{grn_id}", response_model=GRNOut)
async def update_grn(
    grn_id: uuid.UUID,
    payload: Dict[str, Any] = Body(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("receipts", "create")),
):
    """Update received date and invoice/notes on a Goods Receipt Note."""
    grn = (await db.execute(select(GoodsReceiptNote).where(GoodsReceiptNote.id == grn_id))).scalar_one_or_none()
    if not grn:
        raise HTTPException(status_code=404, detail="Stock receipt (GRN) not found.")

    if "received_date" in payload and payload.get("received_date"):
        grn.received_date = str(payload.get("received_date")).strip()
    if "notes" in payload:
        grn.notes = str(payload.get("notes") or "").strip() or None

    db.add(AuditHistory(
        actor_id=current_user.id,
        action="UPDATE_GRN",
        entity_type="GOODS_RECEIPT_NOTE",
        entity_id=grn_id,
        after_state={"grn_number": grn.grn_number, "received_date": grn.received_date, "notes": grn.notes},
    ))
    await db.commit()
    await db.refresh(grn)
    return grn


@router.delete("/{grn_id}")
async def delete_or_cancel_grn(
    grn_id: uuid.UUID,
    force: bool = Query(False),
    db: AsyncSession = Depends(get_db),
    manager: User = Depends(require_permission("receipts", "post")),
):
    """Delete a DRAFT/CANCELLED GRN, or force-cancel a POSTED GRN (retaining ledger history)."""
    grn = (await db.execute(select(GoodsReceiptNote).where(GoodsReceiptNote.id == grn_id))).scalar_one_or_none()
    if not grn:
        raise HTTPException(status_code=404, detail="Stock receipt (GRN) not found.")

    has_movements = (grn.posted_at is not None) or bool(
        (await db.execute(
            select(func.count(StockMovement.id)).where(StockMovement.source_id == grn_id)
        )).scalar() or 0
    )

    if grn.status == "POSTED" and not force:
        raise HTTPException(
            status_code=409,
            detail=f"Cannot delete {grn.grn_number} because it is already POSTED to the stock ledger.",
        )

    if not has_movements and grn.status != "POSTED":
        for line in list(grn.lines or []):
            await db.delete(line)
        await db.delete(grn)
        db.add(AuditHistory(
            actor_id=manager.id,
            action="DELETE_GRN",
            entity_type="GOODS_RECEIPT_NOTE",
            entity_id=grn_id,
            after_state={"grn_number": grn.grn_number, "deleted": True},
        ))
        await db.commit()
        return {"id": str(grn_id), "grn_number": grn.grn_number, "deleted": True, "message": f"Receipt {grn.grn_number} deleted."}

    # Reverse any un-reversed posted stock movements idempotently (works for both POSTED force-cancel and previously CANCELLED GRNs)
    reversed_total = Decimal("0.0000")
    for line in list(grn.lines or []):
        rev_key = f"GRN-REV-{grn.id}-LINE-{line.id}"
        already_rev = (await db.execute(
            select(StockMovement.id).where(StockMovement.idempotency_key == rev_key)
        )).scalar_one_or_none()
        if already_rev:
            continue

        bal = (await db.execute(
            select(StockBalance).where(
                StockBalance.product_id == line.product_id,
                StockBalance.batch_id == line.batch_id,
                StockBalance.condition == line.condition,
                StockBalance.location == line.location,
            )
        )).scalar_one_or_none()
        avail = Decimal(str(bal.quantity)) if bal and bal.quantity else Decimal("0.0000")
        qty_to_reverse = min(Decimal(str(line.received_quantity or 0)), max(Decimal("0.0000"), avail))
        if qty_to_reverse > 0:
            await post_stock_movement(
                db,
                idempotency_key=rev_key,
                document_type="RECEIPT",
                source_id=grn.id,
                source_line_id=line.id,
                product_id=line.product_id,
                batch_id=line.batch_id,
                condition=line.condition,
                location=line.location,
                quantity_delta=-qty_to_reverse,
                unit_cost=line.unit_cost,
                user_id=manager.id,
            )
            batch = (await db.execute(select(Batch).where(Batch.id == line.batch_id))).scalar_one_or_none()
            if batch:
                batch.received_quantity = max(Decimal("0.0000"), Decimal(str(batch.received_quantity or 0)) - qty_to_reverse)
            reversed_total += qty_to_reverse

    was_cancelled = grn.status == "CANCELLED"
    grn.status = "CANCELLED"
    if not was_cancelled or reversed_total > 0:
        db.add(AuditHistory(
            actor_id=manager.id,
            action="CANCEL_GRN",
            entity_type="GOODS_RECEIPT_NOTE",
            entity_id=grn_id,
            after_state={"grn_number": grn.grn_number, "status": "CANCELLED", "reversed_units": str(reversed_total)},
        ))
        await db.commit()
        rev_txt = f"{float(reversed_total):g}"
        return {
            "id": str(grn_id),
            "grn_number": grn.grn_number,
            "deleted": False,
            "reversed_units": float(reversed_total),
            "message": f"Receipt {grn.grn_number} cancelled and {rev_txt} unit(s) reversed from stock.",
        }

    return {
        "id": str(grn_id),
        "grn_number": grn.grn_number,
        "deleted": False,
        "reversed_units": 0.0,
        "message": f"Receipt {grn.grn_number} is already cancelled and its stock has already been reversed.",
    }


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
