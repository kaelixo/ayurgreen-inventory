import uuid
from decimal import Decimal
from typing import Optional, List
from datetime import datetime, date
from pydantic import BaseModel, ConfigDict, Field

# ─── Sale Schemas (Module 12) ────────────────────────────────────────────────

class SaleEventCreate(BaseModel):
    external_bill_id: str
    revision: int = 1
    line_id: str
    product_id: uuid.UUID
    batch_id: uuid.UUID
    quantity: Decimal = Field(..., gt=Decimal("0"))
    price_snapshot: Decimal = Field(..., gt=Decimal("0"))
    is_paid: bool = False
    paid_at: Optional[datetime] = None

class SaleEventOut(BaseModel):
    id: uuid.UUID
    external_bill_id: str
    revision: int
    line_id: str
    idempotency_key: str
    product_id: uuid.UUID
    batch_id: uuid.UUID
    quantity: Decimal
    price_snapshot: Decimal
    is_paid: bool
    paid_at: Optional[datetime] = None
    status: str
    exception_reason: Optional[str] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)

class ManualIssueCreate(BaseModel):
    reason: str = Field(..., pattern="^(SAMPLE|INTERNAL_USE|R_AND_D|MARKETING)$")
    product_id: uuid.UUID
    batch_id: uuid.UUID
    quantity: Decimal = Field(..., gt=Decimal("0"))
    location: str = "MAIN_STORE"

class ManualIssueOut(BaseModel):
    id: uuid.UUID
    issue_number: str
    reason: str
    product_id: uuid.UUID
    batch_id: uuid.UUID
    quantity: Decimal
    location: str
    status: str
    requester_id: uuid.UUID
    approver_id: Optional[uuid.UUID] = None
    posted_at: Optional[datetime] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)

# ─── Return & Loss Schemas (Module 13) ───────────────────────────────────────

class StockReturnLossLineCreate(BaseModel):
    product_id: uuid.UUID
    batch_id: uuid.UUID
    quantity: Decimal = Field(..., gt=Decimal("0"))
    from_condition: str = Field(default="AVAILABLE", pattern="^(AVAILABLE|QUARANTINED|DAMAGED)$")
    to_condition: Optional[str] = Field(default=None, pattern="^(AVAILABLE|QUARANTINED|DAMAGED)$")
    location: str = "MAIN_STORE"
    inspection_notes: Optional[str] = None

class StockReturnLossLineOut(BaseModel):
    id: uuid.UUID
    product_id: uuid.UUID
    batch_id: uuid.UUID
    quantity: Decimal
    from_condition: str
    to_condition: Optional[str] = None
    location: str
    inspection_notes: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)

class StockReturnLossCreate(BaseModel):
    doc_type: str = Field(..., pattern="^(CUSTOMER_RETURN|SUPPLIER_RETURN|WRITE_OFF|CONDITION_TRANSFER)$")
    source_reference: Optional[str] = None
    reason: str = Field(..., min_length=3)
    lines: List[StockReturnLossLineCreate] = Field(..., min_length=1)

class StockReturnLossOut(BaseModel):
    id: uuid.UUID
    document_number: str
    doc_type: str
    source_reference: Optional[str] = None
    reason: str
    status: str
    created_by: uuid.UUID
    approved_by: Optional[uuid.UUID] = None
    posted_at: Optional[datetime] = None
    created_at: datetime
    lines: List[StockReturnLossLineOut] = []

    model_config = ConfigDict(from_attributes=True)

# ─── Audit Schemas (Module 14) ───────────────────────────────────────────────

class AuditSessionCreate(BaseModel):
    location: str = "MAIN_STORE"
    product_ids: Optional[List[uuid.UUID]] = None # None means full store audit

class AuditCountEntry(BaseModel):
    line_id: uuid.UUID
    counted_quantity: Decimal = Field(..., ge=Decimal("0"))
    notes: Optional[str] = None

class AuditSessionLineOut(BaseModel):
    id: uuid.UUID
    product_id: uuid.UUID
    batch_id: uuid.UUID
    condition: str
    snapshot_quantity: Decimal
    counted_quantity: Optional[Decimal] = None
    variance: Optional[Decimal] = None
    status: str
    notes: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)

class AuditSessionOut(BaseModel):
    id: uuid.UUID
    session_number: str
    location: str
    status: str
    snapshot_time: datetime
    assigned_counter_id: uuid.UUID
    approved_by: Optional[uuid.UUID] = None
    posted_at: Optional[datetime] = None
    created_at: datetime
    lines: List[AuditSessionLineOut] = []

    model_config = ConfigDict(from_attributes=True)

# ─── Expiry & Availability Schemas (Module 15) ───────────────────────────────

class BatchAvailabilityOut(BaseModel):
    batch_id: uuid.UUID
    batch_code: str
    expiry_date: Optional[date] = None
    days_to_expiry: Optional[int] = None
    condition: str
    physical_on_hand: Decimal
    is_expired: bool
    saleable_available: Decimal
    approved_selling_price: Optional[Decimal] = None

class ProductAvailabilityOut(BaseModel):
    product_id: uuid.UUID
    product_name: str
    sku: str
    total_physical_on_hand: Decimal
    total_saleable_available: Decimal
    total_quarantined_or_damaged: Decimal
    total_expired: Decimal
    batches: List[BatchAvailabilityOut] = []

class ExpiryAlertOut(BaseModel):
    batch_id: uuid.UUID
    batch_code: str
    product_name: str
    sku: str
    expiry_date: date
    days_remaining: int
    quantity_on_hand: Decimal
    alert_tier: str # CRITICAL (<30 days), WARNING (<60 days), NOTICE (<90 days)
