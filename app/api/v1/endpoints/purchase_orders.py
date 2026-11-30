import uuid
from typing import List, Optional
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.api.dependencies import get_current_user, require_permission
from app.models.auth import User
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
