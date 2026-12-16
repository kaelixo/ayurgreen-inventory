from app.core.clock import local_today
import uuid
from decimal import Decimal
from typing import Optional, List
from datetime import date, datetime
from enum import Enum
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

# ─── Batch Schemas ───────────────────────────────────────────────────────────

class BatchCreate(BaseModel):
    product_id: uuid.UUID
    supplier_id: Optional[uuid.UUID] = None
    purchase_order_id: Optional[uuid.UUID] = None
    manufacture_date: Optional[date] = None
    expiry_date: Optional[date] = None
    supplier_batch_ref: Optional[str] = None
    notes: Optional[str] = None
    allow_past_expiry: bool = False

    @model_validator(mode="after")
    def validate_expiry(self) -> "BatchCreate":
        if self.expiry_date and self.expiry_date < local_today() and not self.allow_past_expiry:
            raise ValueError("Expiry date cannot be in the past unless allow_past_expiry is True")
        return self

class BatchOut(BaseModel):
    id: uuid.UUID
    batch_code: str
    product_id: uuid.UUID
    supplier_id: Optional[uuid.UUID] = None
    purchase_order_id: Optional[uuid.UUID] = None
    manufacture_date: Optional[date] = None
    expiry_date: Optional[date] = None
    supplier_batch_ref: Optional[str] = None
    received_quantity: Decimal
    status: str
    notes: Optional[str] = None
    created_at: datetime
    price_versions: List["PriceVersionOut"] = []

    model_config = ConfigDict(from_attributes=True)

# ─── Price Version Schemas ───────────────────────────────────────────────────

class PriceVersionCreate(BaseModel):
    batch_id: uuid.UUID
    purchase_cost: Decimal = Field(..., gt=Decimal("0"))
    mrp: Decimal = Field(..., gt=Decimal("0"))
    selling_price: Decimal = Field(..., gt=Decimal("0"))
    tax_rate_percent: Decimal = Field(default=Decimal("5.00"), ge=Decimal("0"), le=Decimal("100"))
    tax_inclusive: bool = True
    effective_from: Optional[str] = None  # ISO date e.g. "2026-11-23"

    @field_validator("selling_price")
    def selling_price_must_not_exceed_mrp(cls, v: Decimal, info) -> Decimal:
        mrp = info.data.get("mrp")
        if mrp and v > mrp:
            raise ValueError(f"Selling price ({v}) cannot exceed MRP ({mrp})")
        return v

class PriceVersionOut(BaseModel):
    id: uuid.UUID
    batch_id: uuid.UUID
    version_number: int
    purchase_cost: Decimal
    mrp: Decimal
    selling_price: Decimal
    tax_rate_percent: Decimal
    tax_inclusive: bool
    status: str
    approved_by: Optional[uuid.UUID] = None
    effective_from: Optional[str] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)

# ─── Barcode Schemas (Module 08) ─────────────────────────────────────────────

class BarcodeCreateRequest(BaseModel):
    barcode: str = Field(..., min_length=1, max_length=100)
    # Note: barcode MUST be a string to preserve leading zeros like "0012345"
    product_id: Optional[uuid.UUID] = None
    batch_id: Optional[uuid.UUID] = None
    barcode_type: str = Field(default="PRODUCT_LABEL",
        pattern="^(PRODUCT_LABEL|BATCH_LABEL|SUPPLIER_CODE|LEGACY_CODE)$")

class ResolutionStatus(str, Enum):
    RESOLVED = "RESOLVED"
    BATCH_SELECTION_REQUIRED = "BATCH_SELECTION_REQUIRED"
    CONFLICT = "CONFLICT"
    UNKNOWN = "UNKNOWN"

class BatchCandidate(BaseModel):
    batch_id: uuid.UUID
    batch_code: str
    expiry_date: Optional[date] = None
    received_quantity: Decimal
    status: str

class BarcodeResolveRequest(BaseModel):
    code: str = Field(..., min_length=1)
    # Operation context helps the resolver filter relevant batches
    operation_context: str = Field(default="BILLING",
        pattern="^(BILLING|RECEIPT|STOCK_AUDIT)$")

class BarcodeResolveResponse(BaseModel):
    code: str
    resolution_status: ResolutionStatus
    product_id: Optional[uuid.UUID] = None
    product_name: Optional[str] = None
    product_sku: Optional[str] = None
    resolved_batch_id: Optional[uuid.UUID] = None
    resolved_batch_code: Optional[str] = None
    # When BATCH_SELECTION_REQUIRED, return all candidates for the user to choose
    batch_candidates: List[BatchCandidate] = []
    message: str = ""

class BarcodeMapOut(BaseModel):
    id: uuid.UUID
    barcode: str
    product_id: Optional[uuid.UUID] = None
    batch_id: Optional[uuid.UUID] = None
    barcode_type: str
    is_active: bool
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)

# Allow forward reference for PriceVersionOut inside BatchOut
BatchOut.model_rebuild()
