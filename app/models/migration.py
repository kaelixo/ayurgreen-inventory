import uuid
from decimal import Decimal
from typing import Optional, List, Any
from datetime import datetime, timezone
from sqlalchemy import String, Boolean, ForeignKey, Uuid, Numeric, DateTime, Text, Integer, JSON, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

class MigrationImportJob(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """
    MODULE 16 — Legacy Cleanup & Opening Stock Migration Job
    
    Rules:
    - File hash check prevents uploading the exact same file twice.
    - Publication can happen EXACTLY ONCE per job.
    - Unresolved launch SKUs or unapproved costs block publication.
    """
    __tablename__ = "migration_import_jobs"

    job_number: Mapped[str] = mapped_column(String(50), unique=True, index=True, nullable=False) # e.g. MIG-2026-0001
    source_file_name: Mapped[str] = mapped_column(String(200), nullable=False)
    file_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False) # SHA-256

    total_rows: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    valid_rows: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    invalid_rows: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    # Status: UPLOADED, PROFILED, DRY_RUN_PASSED, APPROVED, PUBLISHED, REJECTED
    status: Mapped[str] = mapped_column(String(30), default="UPLOADED", nullable=False)

    uploaded_by: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id"), nullable=False)
    approved_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id"), nullable=True)
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    publication_id: Mapped[Optional[str]] = mapped_column(String(100), unique=True, nullable=True) # e.g. PUB-OPENING-2026
    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    dry_run_summary: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True)
    reconciliation_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    rows: Mapped[List["MigrationStagingRow"]] = relationship(
        "MigrationStagingRow",
        back_populates="job",
        cascade="all, delete-orphan",
        lazy="selectin"
    )


class MigrationStagingRow(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "migration_staging_rows"

    job_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("migration_import_jobs.id"), nullable=False)
    row_index: Mapped[int] = mapped_column(Integer, nullable=False)

    # Raw legacy fields
    legacy_item_id: Mapped[str] = mapped_column(String(100), nullable=False)
    legacy_item_name: Mapped[str] = mapped_column(String(200), nullable=False)
    legacy_category: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    legacy_pack_size: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    legacy_barcode: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    legacy_batch_code: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    legacy_quantity: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    legacy_unit_cost: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 2), nullable=True)

    # Canonical mapping targets
    canonical_product_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), ForeignKey("products.id"), nullable=True)
    canonical_batch_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), ForeignKey("batches.id"), nullable=True)
    
    validated_quantity: Mapped[Decimal] = mapped_column(Numeric(12, 4), default=Decimal("0.0000"), nullable=False)
    validated_unit_cost: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)

    # Validation: VALID, UNMAPPED_PRODUCT, INVALID_QUANTITY, INVALID_COST, BARCODE_CONFLICT
    validation_status: Mapped[str] = mapped_column(String(30), default="UNMAPPED_PRODUCT", nullable=False)
    validation_errors: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    job: Mapped[MigrationImportJob] = relationship("MigrationImportJob", back_populates="rows")

    __table_args__ = (
        UniqueConstraint("job_id", "row_index", name="uq_migration_job_row"),
    )
