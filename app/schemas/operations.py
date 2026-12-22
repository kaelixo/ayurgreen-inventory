import uuid
from decimal import Decimal
from typing import Optional, List, Any, Dict
from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field

class BranchSettingUpdate(BaseModel):
    branch_name: Optional[str] = None
    timezone: Optional[str] = None
    business_day_cutoff_hour: Optional[int] = Field(default=None, ge=0, le=23)
    default_location: Optional[str] = None
    numbering_series_prefix: Optional[str] = None
    gst_rate_percent: Optional[Decimal] = Field(default=None, ge=Decimal("0"), le=Decimal("100"))
    gst_inclusive: Optional[bool] = None
    gstin: Optional[str] = Field(default=None, max_length=20)

class BranchSettingOut(BaseModel):
    id: uuid.UUID
    branch_name: str
    timezone: str
    business_day_cutoff_hour: int
    default_location: str
    numbering_series_prefix: str
    gst_rate_percent: Decimal = Decimal("5.00")
    gst_inclusive: bool = True
    gstin: Optional[str] = "32ACQFA5917N1ZY"
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)

class InventoryPolicyUpdate(BaseModel):
    negative_stock_blocked: Optional[bool] = None
    manager_approval_for_adjustments: Optional[bool] = None
    manager_approval_for_writeoffs: Optional[bool] = None
    expiry_alert_window_days: Optional[int] = Field(default=None, ge=1, le=365)
    costing_method: Optional[str] = Field(default=None, pattern="^(FIFO|WEIGHTED_AVG)$")

class InventoryPolicyOut(BaseModel):
    id: uuid.UUID
    negative_stock_blocked: bool
    manager_approval_for_adjustments: bool
    manager_approval_for_writeoffs: bool
    expiry_alert_window_days: int
    costing_method: str
    version: int
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)

class DeviceProfileCreate(BaseModel):
    device_type: str = Field(..., pattern="^(SCANNER|PRINTER|COUNTER_WORKSTATION)$")
    device_name: str
    model: str = "BPS120"
    connection_mode: str = "USB_HID"
    label_width_mm: Decimal = Decimal("50.00")
    label_height_mm: Decimal = Decimal("25.00")
    dpi: int = 203
    workstation_name: str = "Billing-Counter-01"

class DeviceTestRequest(BaseModel):
    test_scan_sample: Optional[str] = "0012345"
    test_notes: Optional[str] = "Hardware loopback test on counter workstation"

class DeviceProfileOut(BaseModel):
    id: uuid.UUID
    device_type: str
    device_name: str
    model: str
    connection_mode: str
    label_width_mm: Decimal
    label_height_mm: Decimal
    dpi: int
    template_version: str
    workstation_name: str
    is_tested: bool
    test_result_summary: Optional[str] = None
    last_tested_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)

class PrintJobCreate(BaseModel):
    product_id: uuid.UUID
    batch_id: uuid.UUID
    copies: int = Field(default=1, ge=1, le=5000)
    device_id: Optional[uuid.UUID] = None

class PrintJobStatusUpdate(BaseModel):
    status: str = Field(..., pattern="^(PROCESSING|PRINTED|FAILED)$")
    failure_reason: Optional[str] = None

class PrintJobOut(BaseModel):
    id: uuid.UUID
    job_number: str
    product_id: uuid.UUID
    batch_id: uuid.UUID
    barcode_string: str
    copies: int
    status: str
    failure_reason: Optional[str] = None
    label_payload: Optional[Any] = None
    created_at: datetime
    completed_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)

class RestoreDrillRequest(BaseModel):
    backup_name: str = "Pre-Cutover-Baseline-Snapshot"
    simulate_failure: bool = False

class RestoreDrillResponse(BaseModel):
    backup_id: uuid.UUID
    backup_name: str
    file_hash: str
    status: str
    ledger_integrity_checksum: str
    total_balances_verified: int
    total_movements_verified: int
    verified_at: datetime
    message: str

class CutoverGateStatus(BaseModel):
    gate: str
    title: str
    status: str # "PASSED", "BLOCKED"
    details: str

class CutoverChecklistResponse(BaseModel):
    overall_readiness: str # "READY_FOR_GO_LIVE", "BLOCKED"
    verified_at: datetime
    gates: List[CutoverGateStatus] = []
