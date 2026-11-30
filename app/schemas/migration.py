import uuid
from decimal import Decimal
from typing import Optional, List, Any
from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field

class StagingRowInput(BaseModel):
    legacy_item_id: str
    legacy_item_name: str
    legacy_category: Optional[str] = None
    legacy_pack_size: Optional[str] = None
    legacy_barcode: Optional[str] = None
    legacy_batch_code: Optional[str] = None
    legacy_quantity: Decimal = Field(..., ge=Decimal("0"))
    legacy_unit_cost: Optional[Decimal] = Field(default=None, ge=Decimal("0"))
    canonical_product_id: Optional[uuid.UUID] = None

class MigrationJobCreate(BaseModel):
    source_file_name: str
    rows: List[StagingRowInput] = Field(..., min_length=1)

class MapRowRequest(BaseModel):
    canonical_product_id: uuid.UUID
    canonical_batch_id: Optional[uuid.UUID] = None
    validated_quantity: Optional[Decimal] = Field(default=None, gt=Decimal("0"))
    validated_unit_cost: Optional[Decimal] = Field(default=None, ge=Decimal("0"))

class MigrationStagingRowOut(BaseModel):
    id: uuid.UUID
    job_id: uuid.UUID
    row_index: int
    legacy_item_id: str
    legacy_item_name: str
    legacy_category: Optional[str] = None
    legacy_pack_size: Optional[str] = None
    legacy_barcode: Optional[str] = None
    legacy_batch_code: Optional[str] = None
    legacy_quantity: Decimal
    legacy_unit_cost: Optional[Decimal] = None
    canonical_product_id: Optional[uuid.UUID] = None
    canonical_batch_id: Optional[uuid.UUID] = None
    validated_quantity: Decimal
    validated_unit_cost: Decimal
    validation_status: str
    validation_errors: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)

class DryRunResponse(BaseModel):
    job_id: uuid.UUID
    total_rows: int
    valid_rows: int
    invalid_rows: int
    total_opening_quantity: Decimal
    total_opening_valuation: Decimal
    can_publish: bool
    blockers: List[str] = []

class PublishOpeningStockRequest(BaseModel):
    publication_id: str = Field(..., min_length=3, max_length=100) # e.g. "PUB-AYURGREEN-OPENING-2026"
    reconciliation_notes: Optional[str] = None

class MigrationJobOut(BaseModel):
    id: uuid.UUID
    job_number: str
    source_file_name: str
    file_hash: str
    total_rows: int
    valid_rows: int
    invalid_rows: int
    status: str
    uploaded_by: uuid.UUID
    approved_by: Optional[uuid.UUID] = None
    approved_at: Optional[datetime] = None
    publication_id: Optional[str] = None
    published_at: Optional[datetime] = None
    dry_run_summary: Optional[Any] = None
    reconciliation_notes: Optional[str] = None
    created_at: datetime
    rows: List[MigrationStagingRowOut] = []

    model_config = ConfigDict(from_attributes=True)
