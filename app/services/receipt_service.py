from app.services.numbering import next_document_number
from app.core.clock import local_today
import uuid
from decimal import Decimal
from typing import List, Optional
from datetime import datetime, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from fastapi import HTTPException, status

from app.models.receipt import GoodsReceiptNote, GRNLine
from app.models.batch import Batch
from app.models.purchase_order import PurchaseOrder, PurchaseOrderLine
from app.models.supplier import Supplier
from app.models.audit import AuditHistory
from app.services.ledger_service import post_stock_movement, enqueue_outbox_event


async def _generate_grn_number(db: AsyncSession) -> str:
    from datetime import date
    year = local_today().year
    return await next_document_number(db, GoodsReceiptNote.grn_number, f"GRN-{year}-")


class GRNLineInput:
    def __init__(self, product_id, batch_id, received_quantity,
                 unit_cost, location="MAIN_STORE", condition="AVAILABLE",
                 labels_to_print=0, po_line_id=None):
        self.product_id = product_id
        self.batch_id = batch_id
        self.received_quantity = received_quantity
        self.unit_cost = unit_cost
        self.location = location
        self.condition = condition
        self.labels_to_print = labels_to_print
        self.po_line_id = po_line_id


async def create_grn_draft(
    db: AsyncSession,
    supplier_id: uuid.UUID,
    received_date: str,
    lines: List[GRNLineInput],
    purchase_order_id: Optional[uuid.UUID],
    notes: Optional[str],
    user_id: uuid.UUID
) -> GoodsReceiptNote:
    """
    MODULE 10 — Create GRN in DRAFT state.
    At this point stock has NOT moved yet.
    Staff fills in what they physically counted.
    """
    # Verify supplier
    supplier = (await db.execute(select(Supplier).where(Supplier.id == supplier_id))).scalar_one_or_none()
    if not supplier:
        raise HTTPException(status_code=404, detail="Supplier not found.")

    # If linked to PO, verify it's APPROVED
    if purchase_order_id:
        po = (await db.execute(
            select(PurchaseOrder).where(PurchaseOrder.id == purchase_order_id)
        )).scalar_one_or_none()
        if not po:
            raise HTTPException(status_code=404, detail="Purchase Order not found.")
        if po.status not in ("APPROVED", "PARTIALLY_RECEIVED"):
            raise HTTPException(
                status_code=400,
                detail=f"Cannot create GRN for PO with status '{po.status}'. Must be APPROVED."
            )

    if not lines:
        raise HTTPException(status_code=400, detail="GRN must have at least 1 line.")

    # Verify all batches exist
    for line in lines:
        batch = (await db.execute(select(Batch).where(Batch.id == line.batch_id))).scalar_one_or_none()
        if not batch:
            raise HTTPException(status_code=404, detail=f"Batch {line.batch_id} not found.")

    grn_number = await _generate_grn_number(db)
    grn = GoodsReceiptNote(
        grn_number=grn_number,
        purchase_order_id=purchase_order_id,
        supplier_id=supplier_id,
        received_date=received_date,
        status="DRAFT",
        notes=notes,
        created_by=user_id
    )
    db.add(grn)
    await db.flush()

    for line in lines:
        grn_line = GRNLine(
            grn_id=grn.id,
            po_line_id=line.po_line_id,
            product_id=line.product_id,
            batch_id=line.batch_id,
            received_quantity=line.received_quantity,
            unit_cost=line.unit_cost,
            location=line.location,
            condition=line.condition,
            labels_to_print=line.labels_to_print,
            labels_printed=False
        )
        db.add(grn_line)

    db.add(AuditHistory(
        actor_id=user_id,
        action="CREATE",
        entity_type="GRN",
        entity_id=grn.id,
        after_state={"grn_number": grn_number, "status": "DRAFT", "line_count": len(lines)}
    ))
    await db.commit()
    await db.refresh(grn)
    return grn


async def post_grn(
    db: AsyncSession,
    grn_id: uuid.UUID,
    user_id: uuid.UUID
) -> GoodsReceiptNote:
    """
    MODULE 10 — POST a DRAFT GRN.

    This is a critical transactional operation:
    1. Verify GRN is in DRAFT state
    2. For each line:
       a. Post StockMovement (immutable ledger entry)
       b. Update StockBalance (the running total) — with row lock
       c. Update Batch status to ACTIVE
       d. Update PO line received quantity (if linked)
    3. Queue OutboxEvent for label printing
    4. Mark GRN as POSTED

    If ANYTHING fails, the whole transaction rolls back.
    A GRN can only be posted ONCE (idempotency_key prevents double-post).
    """
    # Load GRN with its lines
    grn = (await db.execute(
        select(GoodsReceiptNote).where(GoodsReceiptNote.id == grn_id)
    )).scalar_one_or_none()

    if not grn:
        raise HTTPException(status_code=404, detail="GRN not found.")
    if grn.status != "DRAFT":
        raise HTTPException(
            status_code=400,
            detail=f"Only DRAFT GRNs can be posted. Current status: {grn.status}"
        )
    if not grn.lines:
        raise HTTPException(status_code=400, detail="Cannot post a GRN with no lines.")

    total_labels_needed = 0

    for line in grn.lines:
        # Build a unique idempotency key for each line
        # Format: GRN-{grn_id}-LINE-{line_id}
        # If this exact key exists, it means this line was already posted
        idempotency_key = f"GRN-{grn.id}-LINE-{line.id}"

        # POST the stock movement (this updates balance and writes ledger entry)
        await post_stock_movement(
            db,
            idempotency_key=idempotency_key,
            document_type="RECEIPT",
            source_id=grn.id,
            source_line_id=line.id,
            product_id=line.product_id,
            batch_id=line.batch_id,
            condition=line.condition,
            location=line.location,
            quantity_delta=line.received_quantity,   # Positive = stock coming IN
            unit_cost=line.unit_cost,
            user_id=user_id
        )

        # Update the batch: set received quantity and activate it
        batch = (await db.execute(
            select(Batch).where(Batch.id == line.batch_id).with_for_update()
        )).scalar_one_or_none()
        if batch:
            batch.received_quantity += line.received_quantity
            batch.status = "ACTIVE"

        # Update PO line received quantity if linked
        if line.po_line_id:
            po_line = (await db.execute(
                select(PurchaseOrderLine).where(PurchaseOrderLine.id == line.po_line_id).with_for_update()
            )).scalar_one_or_none()
            if po_line:
                po_line.received_quantity += line.received_quantity

        total_labels_needed += line.labels_to_print

    # Update PO overall status (PARTIALLY or FULLY received)
    if grn.purchase_order_id:
        po = (await db.execute(
            select(PurchaseOrder).where(PurchaseOrder.id == grn.purchase_order_id).with_for_update()
        )).scalar_one_or_none()
        if po:
            po_lines = (await db.execute(
                select(PurchaseOrderLine).where(PurchaseOrderLine.purchase_order_id == po.id)
            )).scalars().all()
            all_received = all(
                pl.received_quantity >= pl.ordered_quantity for pl in po_lines
            )
            po.status = "FULLY_RECEIVED" if all_received else "PARTIALLY_RECEIVED"

    # Queue label printing event in outbox (INSIDE same transaction)
    if total_labels_needed > 0:
        await enqueue_outbox_event(
            db,
            event_type="PRINT_LABELS",
            payload={
                "grn_id": str(grn.id),
                "grn_number": grn.grn_number,
                "total_labels": total_labels_needed
            }
        )

    # Mark GRN as POSTED
    grn.status = "POSTED"
    grn.posted_at = datetime.now(timezone.utc)
    grn.posted_by = user_id

    db.add(AuditHistory(
        actor_id=user_id,
        action="POST",
        entity_type="GRN",
        entity_id=grn.id,
        before_state={"status": "DRAFT"},
        after_state={"status": "POSTED", "posted_at": grn.posted_at.isoformat()}
    ))

    await db.commit()
    await db.refresh(grn)
    return grn


async def get_grn_list(
    db: AsyncSession,
    supplier_id: Optional[uuid.UUID] = None,
    status_filter: Optional[str] = None
) -> List[GoodsReceiptNote]:
    stmt = select(GoodsReceiptNote)
    if supplier_id:
        stmt = stmt.where(GoodsReceiptNote.supplier_id == supplier_id)
    if status_filter:
        stmt = stmt.where(GoodsReceiptNote.status == status_filter)
    stmt = stmt.order_by(GoodsReceiptNote.created_at.desc())
    result = await db.execute(stmt)
    return list(result.scalars().all())
