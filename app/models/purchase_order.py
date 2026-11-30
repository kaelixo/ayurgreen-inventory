import uuid
from decimal import Decimal
from typing import Optional, List
from sqlalchemy import String, Boolean, ForeignKey, Uuid, Numeric, Text, DateTime, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import func
from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

class PurchaseOrder(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """
    MODULE 06 — Purchase Order Header
    
    The lifecycle of a PO:
    DRAFT → APPROVED → PARTIALLY_RECEIVED → FULLY_RECEIVED
                   ↘ CANCELLED
    
    - DRAFT: being edited, not yet sent to supplier
    - APPROVED: manager approved, locked for editing
    - PARTIALLY_RECEIVED: some items received, waiting for rest
    - FULLY_RECEIVED: all items received
    - CANCELLED: cancelled before receiving
    """
    __tablename__ = "purchase_orders"

    po_number: Mapped[str] = mapped_column(String(30), unique=True, index=True, nullable=False)  # e.g. PO-2026-0001
    supplier_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("suppliers.id"), nullable=False)

    status: Mapped[str] = mapped_column(String(30), default="DRAFT", nullable=False)
    # DRAFT, APPROVED, PARTIALLY_RECEIVED, FULLY_RECEIVED, CANCELLED

    ordered_date: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)  # ISO date string
    expected_delivery_date: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    
    # Approval tracking
    approved_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id"), nullable=True)
    approved_at: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)

    created_by: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id"), nullable=False)

    # Relationships
    supplier: Mapped["Supplier"] = relationship("Supplier", back_populates="purchase_orders", lazy="selectin")
    lines: Mapped[List["PurchaseOrderLine"]] = relationship("PurchaseOrderLine", back_populates="purchase_order", lazy="selectin")


class PurchaseOrderLine(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """
    MODULE 06 — Purchase Order Line Item
    Each line = one product being ordered.
    e.g. Line 1: Cardamom 80g x 100 packs @ ₹45 each
    """
    __tablename__ = "purchase_order_lines"

    purchase_order_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("purchase_orders.id"), nullable=False)
    product_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("products.id"), nullable=False)

    ordered_quantity: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    received_quantity: Mapped[Decimal] = mapped_column(Numeric(12, 4), default=Decimal("0.0000"), nullable=False)
    cancelled_quantity: Mapped[Decimal] = mapped_column(Numeric(12, 4), default=Decimal("0.0000"), nullable=False)

    # Price at time of ordering (can differ from current selling price)
    unit_purchase_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    
    purchase_unit_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("unit_masters.id"), nullable=False)
    
    line_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # Relationships
    purchase_order: Mapped[PurchaseOrder] = relationship("PurchaseOrder", back_populates="lines")
