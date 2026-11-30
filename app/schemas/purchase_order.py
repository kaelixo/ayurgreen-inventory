import uuid
from decimal import Decimal
from typing import Optional, List
from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field
from app.schemas.supplier import SupplierOut

# ─── Purchase Order Schemas ──────────────────────────────────────────────────

class POLineCreate(BaseModel):
    product_id: uuid.UUID
    ordered_quantity: Decimal = Field(..., gt=Decimal("0"))
    unit_purchase_price: Decimal = Field(..., gt=Decimal("0"))
    purchase_unit_id: uuid.UUID
    line_notes: Optional[str] = None

class POLineOut(BaseModel):
    id: uuid.UUID
    product_id: uuid.UUID
    ordered_quantity: Decimal
    received_quantity: Decimal
    cancelled_quantity: Decimal
    unit_purchase_price: Decimal
    purchase_unit_id: uuid.UUID
    line_notes: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)

class PurchaseOrderCreate(BaseModel):
    supplier_id: uuid.UUID
    ordered_date: Optional[str] = None       # e.g. "2026-11-23"
    expected_delivery_date: Optional[str] = None
    notes: Optional[str] = None
    lines: List[POLineCreate] = Field(..., min_length=1)

class PurchaseOrderOut(BaseModel):
    id: uuid.UUID
    po_number: str
    supplier_id: uuid.UUID
    status: str
    ordered_date: Optional[str] = None
    expected_delivery_date: Optional[str] = None
    notes: Optional[str] = None
    approved_by: Optional[uuid.UUID] = None
    approved_at: Optional[str] = None
    created_at: datetime
    supplier: Optional[SupplierOut] = None
    lines: List[POLineOut] = []

    model_config = ConfigDict(from_attributes=True)

class POApproveRequest(BaseModel):
    notes: Optional[str] = None
