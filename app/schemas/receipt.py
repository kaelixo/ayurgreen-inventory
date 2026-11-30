import uuid
from decimal import Decimal
from typing import Optional, List
from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field

# ─── GRN Line Schemas ─────────────────────────────────────────────────────────

class GRNLineCreate(BaseModel):
    product_id: uuid.UUID
    batch_id: uuid.UUID
    received_quantity: Decimal = Field(..., gt=Decimal("0"))
    unit_cost: Decimal = Field(..., gt=Decimal("0"))
    location: str = Field(default="MAIN_STORE", max_length=50)
    condition: str = Field(default="AVAILABLE", pattern="^(AVAILABLE|QUARANTINED|DAMAGED)$")
    labels_to_print: int = Field(default=0, ge=0)
    po_line_id: Optional[uuid.UUID] = None

class GRNLineOut(BaseModel):
    id: uuid.UUID
    grn_id: uuid.UUID
    product_id: uuid.UUID
    batch_id: uuid.UUID
    received_quantity: Decimal
    unit_cost: Decimal
    location: str
    condition: str
    labels_to_print: int
    labels_printed: bool
    po_line_id: Optional[uuid.UUID] = None

    model_config = ConfigDict(from_attributes=True)

# ─── GRN Header Schemas ───────────────────────────────────────────────────────

class GRNCreate(BaseModel):
    supplier_id: uuid.UUID
    received_date: str = Field(..., description="ISO date e.g. 2026-11-23")
    purchase_order_id: Optional[uuid.UUID] = None
    notes: Optional[str] = None
    lines: List[GRNLineCreate] = Field(..., min_length=1)

class GRNOut(BaseModel):
    id: uuid.UUID
    grn_number: str
    supplier_id: uuid.UUID
    purchase_order_id: Optional[uuid.UUID] = None
    received_date: str
    status: str
    notes: Optional[str] = None
    posted_at: Optional[datetime] = None
    posted_by: Optional[uuid.UUID] = None
    created_at: datetime
    lines: List[GRNLineOut] = []

    model_config = ConfigDict(from_attributes=True)

# ─── Stock Balance / Movement Schemas ─────────────────────────────────────────

class StockBalanceOut(BaseModel):
    id: uuid.UUID
    product_id: uuid.UUID
    batch_id: uuid.UUID
    condition: str
    location: str
    quantity: Decimal
    version: int
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)

class StockMovementOut(BaseModel):
    id: uuid.UUID
    document_type: str
    source_id: uuid.UUID
    idempotency_key: str
    product_id: uuid.UUID
    batch_id: uuid.UUID
    condition: str
    location: str
    quantity: Decimal          # Positive = IN, Negative = OUT
    unit_cost_snapshot: Optional[Decimal] = None
    posted_at: datetime

    model_config = ConfigDict(from_attributes=True)
