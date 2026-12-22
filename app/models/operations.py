import uuid
from decimal import Decimal
from typing import Optional, Any
from datetime import datetime, timezone
from sqlalchemy import String, Boolean, ForeignKey, Uuid, Numeric, DateTime, Text, Integer, JSON
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

class BranchSetting(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """
    MODULE 20 — Branch Settings
    Tracks branch identity, business-day policy, and default location.
    """
    __tablename__ = "branch_settings"

    branch_name: Mapped[str] = mapped_column(String(100), default="Ayurgreen Spices & Herbals - Main Branch", nullable=False)
    timezone: Mapped[str] = mapped_column(String(50), default="Asia/Kolkata", nullable=False)
    business_day_cutoff_hour: Mapped[int] = mapped_column(Integer, default=21, nullable=False) # 9:00 PM cutoff
    default_location: Mapped[str] = mapped_column(String(50), default="MAIN_STORE", nullable=False)
    numbering_series_prefix: Mapped[str] = mapped_column(String(20), default="AYUR", nullable=False)
    gst_rate_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("5.00"), nullable=False)
    gst_inclusive: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    gstin: Mapped[Optional[str]] = mapped_column(String(20), default="32ACQFA5917N1ZY", nullable=True)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id"), nullable=True)


class InventoryPolicy(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """
    MODULE 20 — Inventory Policy
    Configures approval controls, negative stock block, and expiry alert windows.
    """
    __tablename__ = "inventory_policies"

    negative_stock_blocked: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    manager_approval_for_adjustments: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    manager_approval_for_writeoffs: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    expiry_alert_window_days: Mapped[int] = mapped_column(Integer, default=90, nullable=False)
    costing_method: Mapped[str] = mapped_column(String(30), default="FIFO", nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id"), nullable=True)


class DeviceProfile(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """
    MODULE 20 — Tested Hardware Profiles
    Records tested counter workstation hardware (BOXP BPS120 printer/scanner).
    """
    __tablename__ = "device_profiles"

    device_type: Mapped[str] = mapped_column(String(50), nullable=False) # SCANNER, PRINTER, COUNTER_WORKSTATION
    device_name: Mapped[str] = mapped_column(String(100), nullable=False) # e.g. "BOXP BPS120 Label Printer"
    model: Mapped[str] = mapped_column(String(100), default="BPS120", nullable=False)
    connection_mode: Mapped[str] = mapped_column(String(50), default="USB_HID", nullable=False) # USB_HID, USB_VIRTUAL_COM
    
    # 50x25 mm label specifications
    label_width_mm: Mapped[Decimal] = mapped_column(Numeric(6, 2), default=Decimal("50.00"), nullable=False)
    label_height_mm: Mapped[Decimal] = mapped_column(Numeric(6, 2), default=Decimal("25.00"), nullable=False)
    dpi: Mapped[int] = mapped_column(Integer, default=203, nullable=False)
    template_version: Mapped[str] = mapped_column(String(20), default="v1.0", nullable=False)

    workstation_name: Mapped[str] = mapped_column(String(100), default="Billing-Counter-01", nullable=False)
    is_tested: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    test_result_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    last_tested_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    tested_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id"), nullable=True)


class PrintJob(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """
    MODULE 20 & 11 — Physical Print Job Execution Record
    """
    __tablename__ = "print_jobs"

    job_number: Mapped[str] = mapped_column(String(50), unique=True, index=True, nullable=False)
    product_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("products.id"), nullable=False)
    batch_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("batches.id"), nullable=False)
    barcode_string: Mapped[str] = mapped_column(String(100), nullable=False)
    copies: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    
    status: Mapped[str] = mapped_column(String(30), default="QUEUED", nullable=False) # QUEUED, PROCESSING, PRINTED, FAILED
    failure_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    
    device_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), ForeignKey("device_profiles.id"), nullable=True)
    label_payload: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True) # Data sent to local printer driver
    requested_by: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id"), nullable=False)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class BackupLog(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """
    MODULE 20 — Disaster Recovery & Backup Verification Log
    """
    __tablename__ = "backup_logs"

    backup_name: Mapped[str] = mapped_column(String(150), nullable=False)
    backup_type: Mapped[str] = mapped_column(String(50), default="CUTOVER_SNAPSHOT", nullable=False)
    file_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    
    status: Mapped[str] = mapped_column(String(30), default="COMPLETED", nullable=False) # COMPLETED, VERIFIED_RESTORE, FAILED
    restore_tested: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    restore_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    verified_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    verified_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id"), nullable=True)
