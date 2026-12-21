import uuid
from datetime import date
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Body, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.api.dependencies import get_current_user, require_permission
from app.models.audit import AuditHistory
from app.models.auth import User
from app.models.purchase_order import PurchaseOrder, PurchaseOrderLine
from app.models.receipt import GoodsReceiptNote
from app.schemas.purchase_order import PurchaseOrderCreate, PurchaseOrderOut, POApproveRequest
from app.services.purchase_order_service import (
    create_purchase_order, approve_purchase_order,
    cancel_purchase_order, get_purchase_orders
)

router = APIRouter(prefix="/purchase-orders", tags=["Purchase Orders (Module 06)"])

@router.get("", response_model=List[PurchaseOrderOut])
async def list_purchase_orders(
    supplier_id: Optional[uuid.UUID] = Query(None),
    status: Optional[str] = Query(None, description="DRAFT | APPROVED | PARTIALLY_RECEIVED | FULLY_RECEIVED | CANCELLED"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """List purchase orders with optional filters."""
    return await get_purchase_orders(db, supplier_id=supplier_id, status=status)

@router.post("", response_model=PurchaseOrderOut, status_code=201)
async def create_po(
    data: PurchaseOrderCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("purchase_orders", "create"))
):
    """
    Create a Draft Purchase Order with line items.
    PO number is auto-generated (e.g. PO-2026-0001).
    """
    return await create_purchase_order(db, data, current_user.id)

@router.post("/{po_id}/approve", response_model=PurchaseOrderOut)
async def approve_po(
    po_id: uuid.UUID,
    data: POApproveRequest,
    db: AsyncSession = Depends(get_db),
    manager: User = Depends(require_permission("purchase_orders", "approve"))
):
    """
    Approve a DRAFT PO. After approval, it cannot be edited.
    Only managers can approve.
    """
    return await approve_purchase_order(db, po_id, data, manager.id)

@router.post("/{po_id}/cancel", response_model=PurchaseOrderOut)
async def cancel_po(
    po_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("purchase_orders", "edit_draft"))
):
    """Cancel a PO that hasn't been fully received yet."""
    return await cancel_purchase_order(db, po_id, current_user.id)


@router.patch("/{po_id}", response_model=PurchaseOrderOut)
async def update_po(
    po_id: uuid.UUID,
    payload: Dict[str, Any] = Body(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("purchase_orders", "edit_draft")),
):
    """Update expected delivery date and notes on a Purchase Order."""
    po = (await db.execute(select(PurchaseOrder).where(PurchaseOrder.id == po_id))).scalar_one_or_none()
    if not po:
        raise HTTPException(status_code=404, detail="Purchase Order not found.")

    if "expected_delivery_date" in payload:
        raw_date = payload.get("expected_delivery_date")
        po.expected_delivery_date = date.fromisoformat(raw_date) if raw_date else None
    if "notes" in payload:
        po.notes = str(payload.get("notes") or "").strip() or None

    db.add(AuditHistory(
        actor_id=current_user.id,
        action="UPDATE_PO",
        entity_type="PURCHASE_ORDER",
        entity_id=po_id,
        after_state={"po_number": po.po_number, "expected_delivery_date": str(po.expected_delivery_date or ""), "notes": po.notes},
    ))
    await db.commit()
    await db.refresh(po)
    return po


@router.delete("/{po_id}")
async def delete_or_cancel_po(
    po_id: uuid.UUID,
    force: bool = Query(False),
    db: AsyncSession = Depends(get_db),
    manager: User = Depends(require_permission("purchase_orders", "approve")),
):
    """Delete a DRAFT/CANCELLED PO with no receipts, or force-cancel if approved/received."""
    po = (await db.execute(select(PurchaseOrder).where(PurchaseOrder.id == po_id))).scalar_one_or_none()
    if not po:
        raise HTTPException(status_code=404, detail="Purchase Order not found.")

    grn_count = (
        await db.execute(select(func.count(GoodsReceiptNote.id)).where(GoodsReceiptNote.purchase_order_id == po_id))
    ).scalar() or 0

    if (po.status not in ("DRAFT", "CANCELLED") or grn_count > 0) and not force:
        raise HTTPException(
            status_code=409,
            detail=f"Cannot delete {po.po_number} because its status is {po.status} ({grn_count} receipt(s) linked).",
        )

    if grn_count == 0:
        for line in list(po.lines or []):
            await db.delete(line)
        await db.delete(po)
        db.add(AuditHistory(
            actor_id=manager.id,
            action="DELETE_PO",
            entity_type="PURCHASE_ORDER",
            entity_id=po_id,
            after_state={"po_number": po.po_number, "deleted": True},
        ))
        await db.commit()
        return {"id": str(po_id), "po_number": po.po_number, "deleted": True, "message": f"Purchase Order {po.po_number} deleted."}

    po.status = "CANCELLED"
    db.add(AuditHistory(
        actor_id=manager.id,
        action="CANCEL_PO",
        entity_type="PURCHASE_ORDER",
        entity_id=po_id,
        after_state={"po_number": po.po_number, "status": "CANCELLED"},
    ))
    await db.commit()
    return {"id": str(po_id), "po_number": po.po_number, "deleted": False, "message": f"Purchase Order {po.po_number} cancelled (receipt history retained)."}
