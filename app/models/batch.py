import uuid
from decimal import Decimal
from typing import Optional, List
from datetime import date
from sqlalchemy import String, Boolean, ForeignKey, Uuid, Numeric, Text, Date, UniqueConstraint, Index
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

class Batch(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """
    MODULE 07 — Batch Master
    
    What is a batch?
    When Ayurgreen buys 100 packs of Cardamom from a supplier today,
    those 100 packs form one BATCH. Next month's purchase is a different batch.
    
    Why batches matter:
    - Different purchase cost (price fluctuates)
    - Different expiry dates
    - Track FIFO (first in, first out) for valuation
    - Scan a pack → know exactly which batch it belongs to
    
    Batch lifecycle:
    DRAFT → PENDING_APPROVAL → APPROVED → ACTIVE → EXHAUSTED / EXPIRED
    """
    __tablename__ = "batches"

    batch_code: Mapped[str] = mapped_column(String(50), unique=True, index=True, nullable=False)
    # e.g. BATCH-CARD80G-2026-001

    product_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("products.id"), nullable=False)
    supplier_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), ForeignKey("suppliers.id"), nullable=True)
    purchase_order_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), ForeignKey("purchase_orders.id"), nullable=True)

    # Physical details
    manufacture_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    expiry_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    supplier_batch_ref: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)  # Supplier's own batch number

    # Quantities (in base stock unit e.g. PACK)
    received_quantity: Mapped[Decimal] = mapped_column(Numeric(12, 4), default=Decimal("0.0000"), nullable=False)

    status: Mapped[str] = mapped_column(String(30), default="DRAFT", nullable=False)
    # DRAFT, PENDING_APPROVAL, APPROVED, ACTIVE, EXHAUSTED, QUARANTINED, WRITTEN_OFF

    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_by: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id"), nullable=False)

    # Relationships
    price_versions: Mapped[List["PriceVersion"]] = relationship("PriceVersion", back_populates="batch", lazy="selectin")
    barcodes: Mapped[List["BarcodeMap"]] = relationship("BarcodeMap", back_populates="batch", lazy="selectin")


class PriceVersion(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """
    MODULE 07 — Price Version
    
    Every batch has a price record:
    - Purchase cost (what we paid the supplier)
    - MRP (Maximum Retail Price printed on the pack)
    - Selling price (what we sell to customer)
    - Tax breakdown
    
    Why versions?
    If a manager needs to change the selling price of an existing batch
    (e.g. festive discount), a NEW version is created. Old version is kept
    for audit. Only the APPROVED version is active at any time.
    
    Status: DRAFT → PENDING_APPROVAL → APPROVED
    """
    __tablename__ = "price_versions"

    batch_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("batches.id"), nullable=False)
    version_number: Mapped[int] = mapped_column(default=1, nullable=False)

    # Cost (what we paid)
    purchase_cost: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    
    # MRP printed on the box
    mrp: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    
    # Selling price (what customer pays us)
    selling_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    
    # Tax
    tax_rate_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("5.00"), nullable=False)
    tax_inclusive: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    status: Mapped[str] = mapped_column(String(30), default="DRAFT", nullable=False)
    # DRAFT, PENDING_APPROVAL, APPROVED, SUPERSEDED

    # Who approved it
    approved_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id"), nullable=True)

    effective_from: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)  # ISO date

    batch: Mapped[Batch] = relationship("Batch", back_populates="price_versions")

    __table_args__ = (
        UniqueConstraint("batch_id", "version_number", name="uq_price_version_batch"),
        Index("ix_price_version_batch_status", "batch_id", "status"),
    )


class BarcodeMap(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """
    MODULE 08 — Barcode to Product/Batch Mapping
    
    Why this table exists:
    - A single product can have multiple barcodes (old + new label, supplier barcode, etc.)
    - A barcode must ALWAYS be stored as a STRING to preserve leading zeros
      e.g. "0012345" is NOT the same as 12345
    - One barcode can be linked to: (a) a product only, or (b) a specific batch
    
    Resolution rules (for scanner):
    - If barcode links to ONE batch → RESOLVED
    - If barcode links to product but MULTIPLE batches → BATCH_SELECTION_REQUIRED
    - If barcode maps to multiple different products → CONFLICT (data problem)
    - If not found → UNKNOWN
    """
    __tablename__ = "barcode_maps"

    # ALWAYS store as string — never as integer (leading zeros!)
    barcode: Mapped[str] = mapped_column(String(100), nullable=False, index=True)

    product_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), ForeignKey("products.id"), nullable=True)
    batch_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), ForeignKey("batches.id"), nullable=True)

    barcode_type: Mapped[str] = mapped_column(String(30), default="PRODUCT_LABEL", nullable=False)
    # PRODUCT_LABEL, BATCH_LABEL, SUPPLIER_CODE, LEGACY_CODE

    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    deactivation_reason: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    created_by: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id"), nullable=False)

    batch: Mapped[Optional[Batch]] = relationship("Batch", back_populates="barcodes")

    __table_args__ = (
        Index("ix_barcode_lookup", "barcode", "is_active"),
    )
