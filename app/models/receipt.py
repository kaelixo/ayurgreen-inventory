import uuid
from decimal import Decimal
from typing import Optional, List
from datetime import datetime, timezone
from sqlalchemy import String, ForeignKey, Uuid, Numeric, DateTime, Text, Boolean, Index
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class GoodsReceiptNote(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """
    MODULE 10 — Goods Receipt Note (GRN)

    What happens when stock physically arrives at the store:
    1. Staff creates a GRN (status = DRAFT)
    2. Staff fills in received quantities per batch
    3. Manager reviews and POSTs the GRN
    4. POST action:
       - Writes StockMovement records (immutable ledger entries)
       - Updates StockBalance rows (the running totals)
       - Updates PO received quantities
       - Triggers OutboxEvent for label printing
       - GRN status changes to POSTED (can never be edited again)

    GRN lifecycle: DRAFT → POSTED
                        ↘ CANCELLED (before posting only)
    """
    __tablename__ = "goods_receipt_notes"

    grn_number: Mapped[str] = mapped_column(String(30), unique=True, index=True, nullable=False)
    # Auto-generated: GRN-2026-0001

    purchase_order_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("purchase_orders.id"), nullable=True
    )
    supplier_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("suppliers.id"), nullable=False
    )

    received_date: Mapped[str] = mapped_column(String(20), nullable=False)  # ISO date

    status: Mapped[str] = mapped_column(String(20), default="DRAFT", nullable=False)
    # DRAFT, POSTED, CANCELLED

    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # Set when POSTED
    posted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    posted_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id"), nullable=True)

    created_by: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id"), nullable=False)

    lines: Mapped[List["GRNLine"]] = relationship("GRNLine", back_populates="grn", lazy="selectin")


class GRNLine(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """
    MODULE 10 — GRN Line Item

    Each line represents one batch of one product received.
    e.g. Line 1: Cardamom 80g, Batch BATCH-CARD80G-2026-001, 100 packs @ ₹38 each

    Why track labels_to_print?
    After posting, we need to print exactly this many barcode labels —
    one per pack so each pack can be scanned at billing counter.
    """
    __tablename__ = "grn_lines"

    grn_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("goods_receipt_notes.id"), nullable=False)
    po_line_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("purchase_order_lines.id"), nullable=True
    )

    product_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("products.id"), nullable=False)
    batch_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("batches.id"), nullable=False)

    # What was physically received (in base stock unit e.g. PACK)
    received_quantity: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)

    # Cost at time of receipt (for ledger snapshot)
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)

    # Where this stock is stored
    location: Mapped[str] = mapped_column(String(50), default="MAIN_STORE", nullable=False)
    condition: Mapped[str] = mapped_column(String(30), default="AVAILABLE", nullable=False)

    # How many barcode labels to print for this batch
    labels_to_print: Mapped[int] = mapped_column(default=0, nullable=False)
    labels_printed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    grn: Mapped[GoodsReceiptNote] = relationship("GoodsReceiptNote", back_populates="lines")
