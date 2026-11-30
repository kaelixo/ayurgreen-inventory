import uuid
from decimal import Decimal
from typing import Optional, List
from datetime import datetime, timezone
from sqlalchemy import String, Boolean, ForeignKey, Uuid, Numeric, DateTime, Text, Index, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

class SaleEvent(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """
    MODULE 12 — Sale Event & Paid Delivery Connection
    
    Rules:
    - Deduct confirmed sales ONLY upon confirmed payment (is_paid=True).
    - Unpaid bills deduct 0 stock.
    - Idempotency key (source_bill_id + revision + line_id) ensures 
      retries, split-payment callbacks, or delivery creation never deduct twice.
    """
    __tablename__ = "sale_events"

    external_bill_id: Mapped[str] = mapped_column(String(100), index=True, nullable=False)
    revision: Mapped[int] = mapped_column(default=1, nullable=False)
    line_id: Mapped[str] = mapped_column(String(100), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(150), unique=True, index=True, nullable=False)

    product_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("products.id"), nullable=False)
    batch_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("batches.id"), nullable=False)
    
    quantity: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    price_snapshot: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)

    is_paid: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    paid_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    status: Mapped[str] = mapped_column(String(30), default="PENDING", nullable=False)
    # PENDING, POSTED, EXCEPTION
    exception_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    __table_args__ = (
        UniqueConstraint("external_bill_id", "revision", "line_id", name="uq_sale_bill_rev_line"),
    )


class ManualStockIssue(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """
    MODULE 12 — Manual Stock Issue
    For internal consumption, sampling, or research issues. Requires manager approval.
    """
    __tablename__ = "manual_stock_issues"

    issue_number: Mapped[str] = mapped_column(String(50), unique=True, index=True, nullable=False) # e.g. ISS-2026-0001
    reason: Mapped[str] = mapped_column(String(100), nullable=False) # SAMPLE, INTERNAL_USE, R_AND_D
    product_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("products.id"), nullable=False)
    batch_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("batches.id"), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    location: Mapped[str] = mapped_column(String(50), default="MAIN_STORE", nullable=False)

    status: Mapped[str] = mapped_column(String(30), default="DRAFT", nullable=False) # DRAFT, APPROVED, POSTED, CANCELLED
    requester_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id"), nullable=False)
    approver_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id"), nullable=True)
    posted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class StockReturnLoss(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """
    MODULE 13 — Returns, Damage, Write-offs & Condition Transfers
    
    Types:
    - CUSTOMER_RETURN: physical return from customer (+ stock)
    - SUPPLIER_RETURN: return dispatched back to supplier (- stock)
    - WRITE_OFF: disposal/loss (- stock)
    - CONDITION_TRANSFER: moving between AVAILABLE <-> QUARANTINED <-> DAMAGED (0 net stock)
    """
    __tablename__ = "stock_return_losses"

    document_number: Mapped[str] = mapped_column(String(50), unique=True, index=True, nullable=False)
    doc_type: Mapped[str] = mapped_column(String(30), nullable=False)
    # CUSTOMER_RETURN, SUPPLIER_RETURN, WRITE_OFF, CONDITION_TRANSFER

    source_reference: Mapped[Optional[str]] = mapped_column(String(100), nullable=True) # Original Bill or GRN
    reason: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(30), default="DRAFT", nullable=False) # DRAFT, APPROVED, POSTED, CANCELLED

    created_by: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id"), nullable=False)
    approved_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id"), nullable=True)
    posted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    lines: Mapped[List["StockReturnLossLine"]] = relationship("StockReturnLossLine", back_populates="header", lazy="selectin")


class StockReturnLossLine(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "stock_return_loss_lines"

    header_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("stock_return_losses.id"), nullable=False)
    product_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("products.id"), nullable=False)
    batch_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("batches.id"), nullable=False)

    quantity: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    from_condition: Mapped[str] = mapped_column(String(30), default="AVAILABLE", nullable=False)
    to_condition: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    location: Mapped[str] = mapped_column(String(50), default="MAIN_STORE", nullable=False)
    inspection_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    header: Mapped[StockReturnLoss] = relationship("StockReturnLoss", back_populates="lines")


class AuditSession(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """
    MODULE 14 — Physical Stock Audit & Adjustments
    
    Session takes a snapshot of current system stock, records blind counts,
    calculates variance, and applies manager-approved delta adjustment.
    """
    __tablename__ = "audit_sessions"

    session_number: Mapped[str] = mapped_column(String(50), unique=True, index=True, nullable=False)
    location: Mapped[str] = mapped_column(String(50), default="MAIN_STORE", nullable=False)
    status: Mapped[str] = mapped_column(String(30), default="OPEN", nullable=False)
    # OPEN, COUNTING, PENDING_APPROVAL, POSTED, CANCELLED

    snapshot_time: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )
    assigned_counter_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id"), nullable=False)
    approved_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id"), nullable=True)
    posted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    lines: Mapped[List["AuditSessionLine"]] = relationship("AuditSessionLine", back_populates="session", lazy="selectin")


class AuditSessionLine(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "audit_session_lines"

    session_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("audit_sessions.id"), nullable=False)
    product_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("products.id"), nullable=False)
    batch_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("batches.id"), nullable=False)
    condition: Mapped[str] = mapped_column(String(30), default="AVAILABLE", nullable=False)

    snapshot_quantity: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    counted_quantity: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 4), nullable=True)
    # variance = counted_quantity - snapshot_quantity
    variance: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 4), nullable=True)

    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="PENDING", nullable=False) # PENDING, APPROVED, RECOUNT_REQUIRED

    session: Mapped[AuditSession] = relationship("AuditSession", back_populates="lines")
