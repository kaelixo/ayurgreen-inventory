from app.services.numbering import next_document_number
from app.core.clock import local_today
import uuid
from decimal import Decimal
from typing import List, Optional
from datetime import datetime, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from fastapi import HTTPException, status

from app.models.purchase_order import PurchaseOrder, PurchaseOrderLine
from app.models.supplier import Supplier
from app.models.audit import AuditHistory
from app.schemas.purchase_order import PurchaseOrderCreate, POApproveRequest

async def _generate_po_number(db: AsyncSession) -> str:
    """Auto-generate sequential PO number like PO-2026-0001"""
    from datetime import date
    year = local_today().year
    return await next_document_number(db, PurchaseOrder.po_number, f"PO-{year}-")

async def create_purchase_order(
    db: AsyncSession,
    data: PurchaseOrderCreate,
    user_id: uuid.UUID
) -> PurchaseOrder:
    # 1. Verify supplier exists and is not blacklisted
    supplier = (await db.execute(
        select(Supplier).where(Supplier.id == data.supplier_id)
    )).scalar_one_or_none()
    if not supplier:
        raise HTTPException(status_code=404, detail="Supplier not found.")
    if supplier.is_blacklisted:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot create PO for blacklisted supplier '{supplier.name}'. Reason: {supplier.blacklist_reason}"
        )

    # 2. Check there's at least 1 valid line
    if not data.lines:
        raise HTTPException(status_code=400, detail="Purchase Order must have at least 1 line item.")

    # 3. Generate PO number
    po_number = await _generate_po_number(db)

    # 4. Create PO header
    po = PurchaseOrder(
        po_number=po_number,
        supplier_id=data.supplier_id,
        status="DRAFT",
        ordered_date=data.ordered_date,
        expected_delivery_date=data.expected_delivery_date,
        notes=data.notes,
        created_by=user_id
    )
    db.add(po)
    await db.flush()

    # 5. Create PO lines
    for line_data in data.lines:
        line = PurchaseOrderLine(
            purchase_order_id=po.id,
            product_id=line_data.product_id,
            ordered_quantity=line_data.ordered_quantity,
            received_quantity=Decimal("0.0000"),
            cancelled_quantity=Decimal("0.0000"),
            unit_purchase_price=line_data.unit_purchase_price,
            purchase_unit_id=line_data.purchase_unit_id,
            line_notes=line_data.line_notes
        )
        db.add(line)

    db.add(AuditHistory(
        actor_id=user_id,
        action="CREATE",
        entity_type="PURCHASE_ORDER",
        entity_id=po.id,
        after_state={"po_number": po_number, "supplier": supplier.name, "line_count": len(data.lines)}
    ))
    await db.commit()
    await db.refresh(po)
    return po

async def approve_purchase_order(
    db: AsyncSession,
    po_id: uuid.UUID,
    data: POApproveRequest,
    approver_id: uuid.UUID
) -> PurchaseOrder:
    po = (await db.execute(select(PurchaseOrder).where(PurchaseOrder.id == po_id))).scalar_one_or_none()
    if not po:
        raise HTTPException(status_code=404, detail="Purchase Order not found.")
    if po.status != "DRAFT":
        raise HTTPException(
            status_code=400,
            detail=f"Only DRAFT POs can be approved. Current status: {po.status}"
        )

    po.status = "APPROVED"
    po.approved_by = approver_id
    po.approved_at = datetime.now(timezone.utc).isoformat()

    db.add(AuditHistory(
        actor_id=approver_id,
        action="APPROVE",
        entity_type="PURCHASE_ORDER",
        entity_id=po.id,
        after_state={"po_number": po.po_number, "status": "APPROVED"}
    ))
    await db.commit()
    await db.refresh(po)
    return po

async def cancel_purchase_order(
    db: AsyncSession,
    po_id: uuid.UUID,
    user_id: uuid.UUID
) -> PurchaseOrder:
    po = (await db.execute(select(PurchaseOrder).where(PurchaseOrder.id == po_id))).scalar_one_or_none()
    if not po:
        raise HTTPException(status_code=404, detail="Purchase Order not found.")
    if po.status in ("FULLY_RECEIVED", "CANCELLED"):
        raise HTTPException(status_code=400, detail=f"Cannot cancel a PO with status '{po.status}'.")

    po.status = "CANCELLED"
    db.add(AuditHistory(
        actor_id=user_id,
        action="CANCEL",
        entity_type="PURCHASE_ORDER",
        entity_id=po.id,
        after_state={"status": "CANCELLED"}
    ))
    await db.commit()
    await db.refresh(po)
    return po

async def get_purchase_orders(
    db: AsyncSession,
    supplier_id: Optional[uuid.UUID] = None,
    status: Optional[str] = None
) -> List[PurchaseOrder]:
    stmt = select(PurchaseOrder)
    if supplier_id:
        stmt = stmt.where(PurchaseOrder.supplier_id == supplier_id)
    if status:
        stmt = stmt.where(PurchaseOrder.status == status)
    stmt = stmt.order_by(PurchaseOrder.created_at.desc())
    result = await db.execute(stmt)
    return list(result.scalars().all())
