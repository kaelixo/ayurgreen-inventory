import uuid
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.api.dependencies import get_current_user, require_permission
from app.models.audit import AuditHistory
from app.models.auth import User
from app.models.batch import Batch
from app.models.purchase_order import PurchaseOrder
from app.models.supplier import Supplier
from app.schemas.supplier import SupplierCreate, SupplierUpdate, SupplierBlacklist, SupplierOut
from app.services.supplier_service import (
    create_supplier, get_suppliers, update_supplier, blacklist_supplier
)

router = APIRouter(prefix="/suppliers", tags=["Suppliers (Module 05)"])

@router.get("", response_model=List[SupplierOut])
async def list_suppliers(
    include_inactive: bool = Query(False),
    include_blacklisted: bool = Query(True),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """List all suppliers. Blacklisted suppliers shown with warning flag."""
    return await get_suppliers(db, include_inactive, include_blacklisted)

@router.post("", response_model=SupplierOut, status_code=status.HTTP_201_CREATED)
async def add_supplier(
    data: SupplierCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("purchase_orders", "create"))
):
    """Create a new supplier. Code and normalized name must be unique."""
    return await create_supplier(db, data, current_user.id)

@router.patch("/{supplier_id}", response_model=SupplierOut)
async def edit_supplier(
    supplier_id: uuid.UUID,
    data: SupplierUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("purchase_orders", "edit_draft"))
):
    """Update supplier contact details."""
    return await update_supplier(db, supplier_id, data, current_user.id)

@router.post("/{supplier_id}/blacklist", response_model=SupplierOut)
async def blacklist_supplier_endpoint(
    supplier_id: uuid.UUID,
    data: SupplierBlacklist,
    db: AsyncSession = Depends(get_db),
    manager: User = Depends(require_permission("purchase_orders", "approve"))
):
    """
    Blacklist a supplier — prevents new POs from being created for them.
    Existing POs and history are preserved.
    """
    return await blacklist_supplier(db, supplier_id, data, manager.id)


@router.delete("/{supplier_id}")
async def delete_or_deactivate_supplier(
    supplier_id: uuid.UUID,
    force: bool = Query(False),
    db: AsyncSession = Depends(get_db),
    manager: User = Depends(require_permission("purchase_orders", "approve")),
):
    """Delete an unused supplier permanently, or deactivate when linked POs/batches exist (force=true)."""
    sup = (await db.execute(select(Supplier).where(Supplier.id == supplier_id))).scalar_one_or_none()
    if not sup:
        raise HTTPException(status_code=404, detail="Supplier not found.")

    po_count = (
        await db.execute(select(func.count(PurchaseOrder.id)).where(PurchaseOrder.supplier_id == supplier_id))
    ).scalar() or 0
    batch_count = (
        await db.execute(select(func.count(Batch.id)).where(Batch.supplier_id == supplier_id))
    ).scalar() or 0

    if (po_count > 0 or batch_count > 0) and not force:
        raise HTTPException(
            status_code=409,
            detail=f"Cannot delete supplier '{sup.name}' ({sup.code}) because {po_count} purchase order(s) and {batch_count} batch(es) are linked to it.",
        )

    if po_count == 0 and batch_count == 0:
        await db.delete(sup)
        db.add(AuditHistory(
            actor_id=manager.id,
            action="DELETE_SUPPLIER",
            entity_type="SUPPLIER",
            entity_id=supplier_id,
            after_state={"code": sup.code, "name": sup.name, "deleted": True},
        ))
        await db.commit()
        return {"id": str(supplier_id), "code": sup.code, "deleted": True, "message": f"Supplier '{sup.name}' deleted."}

    sup.is_active = False
    db.add(AuditHistory(
        actor_id=manager.id,
        action="DEACTIVATE_SUPPLIER",
        entity_type="SUPPLIER",
        entity_id=supplier_id,
        after_state={"code": sup.code, "name": sup.name, "is_active": False, "po_count": po_count, "batch_count": batch_count},
    ))
    await db.commit()
    return {"id": str(supplier_id), "code": sup.code, "deleted": False, "message": f"Supplier '{sup.name}' deactivated (linked PO history retained)."}
