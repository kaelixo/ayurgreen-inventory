import uuid
from typing import List, Optional
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.api.dependencies import get_current_user, require_permission
from app.models.auth import User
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
