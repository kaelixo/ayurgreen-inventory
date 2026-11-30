import uuid
from decimal import Decimal
from typing import Optional
from datetime import datetime, timezone
from sqlalchemy import String, ForeignKey, Uuid, Numeric, DateTime, UniqueConstraint, Index, Integer
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class StockBalance(Base, UUIDPrimaryKeyMixin):
    """
    MODULE 09 — Stock Balance (the RUNNING TOTAL)

    This is NOT edited directly. It is updated atomically
    every time a StockMovement is posted.

    Think of it like a bank account balance — you don't
    change the balance directly, you post transactions.

    Why 4 dimensions (product + batch + condition + location)?
    - Same product can have AVAILABLE stock AND DAMAGED stock
    - Same product can be in MAIN_STORE or QUARANTINE area
    - Each combination gets its own balance row
    """
    __tablename__ = "stock_balances"

    product_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("products.id"), nullable=False)
    batch_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("batches.id"), nullable=False)

    condition: Mapped[str] = mapped_column(String(30), default="AVAILABLE", nullable=False)
    # AVAILABLE → can be sold
    # QUARANTINED → held for inspection, cannot sell
    # DAMAGED → physically damaged, cannot sell

    location: Mapped[str] = mapped_column(String(50), default="MAIN_STORE", nullable=False)

    quantity: Mapped[Decimal] = mapped_column(Numeric(12, 4), default=Decimal("0.0000"), nullable=False)

    # Version counter — incremented every time balance changes
    # Used to detect if two requests modified the same row simultaneously
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    __table_args__ = (
        # Only one balance row per unique combination of these 4 fields
        UniqueConstraint("product_id", "batch_id", "condition", "location", name="uq_stock_balance_dim"),
        Index("ix_stock_balance_lookup", "product_id", "batch_id"),
    )


class StockMovement(Base, UUIDPrimaryKeyMixin):
    """
    MODULE 09 — Stock Movement (the IMMUTABLE LEDGER)

    Every single change to stock is recorded here as an immutable row.
    - Positive quantity = stock coming IN  (e.g. +100 from receipt)
    - Negative quantity = stock going OUT  (e.g. -3 from a sale)

    This table is NEVER updated or deleted. It is append-only.

    Why idempotency_key?
    If a network error causes the same request to be sent twice,
    the second request sees the same key and returns the original
    result instead of double-posting.

    document_type tells us WHY the stock moved:
    - RECEIPT → goods received from supplier
    - SALE → sold to customer
    - RETURN_IN → customer returned goods
    - RETURN_OUT → goods returned to supplier
    - AUDIT_ADJUSTMENT → physical count correction
    - WRITE_OFF → damaged / expired goods removed
    - OPENING_BALANCE → initial stock loaded at system launch
    """
    __tablename__ = "stock_movements"

    # What type of document caused this movement
    document_type: Mapped[str] = mapped_column(String(50), nullable=False)

    # Which document caused it (e.g. the GRN id, the sale id)
    source_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    source_line_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)

    # Idempotency key prevents double-posting (like a transaction ID)
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)

    product_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("products.id"), nullable=False)
    batch_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("batches.id"), nullable=False)
    condition: Mapped[str] = mapped_column(String(30), nullable=False)
    location: Mapped[str] = mapped_column(String(50), nullable=False)

    # POSITIVE = stock in, NEGATIVE = stock out
    quantity: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)

    # Snapshot of cost at time of movement (for FIFO valuation in Gate F)
    unit_cost_snapshot: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 2), nullable=True)

    posted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )
    posted_by_user_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id"), nullable=False)

    __table_args__ = (
        Index("ix_movement_source", "source_id"),
        Index("ix_movement_product_batch", "product_id", "batch_id"),
    )


class OutboxEvent(Base, UUIDPrimaryKeyMixin):
    """
    MODULE 09 — Outbox Event (async background tasks)

    When a GRN is posted, we may need to:
    - Print 100 barcode labels on a local counter printer
    - Sync data to an external billing system

    But we can't do this INSIDE the database transaction because:
    - What if the printer is offline? The GRN shouldn't fail!
    - Printers are local USB devices, our server is in the cloud

    Solution: Write an event to this table INSIDE the same transaction.
    A background worker polls this table and processes events independently.
    If printing fails, only the print job retries — the GRN stays posted.
    """
    __tablename__ = "outbox_events"

    event_type: Mapped[str] = mapped_column(String(50), nullable=False)
    # PRINT_LABELS, SYNC_BILLING, SEND_NOTIFICATION

    payload: Mapped[str] = mapped_column(String(2000), nullable=False)  # JSON string

    status: Mapped[str] = mapped_column(String(20), default="PENDING", nullable=False)
    # PENDING, PROCESSING, COMPLETED, FAILED

    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_error: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )
    processed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_outbox_pending", "status", "created_at"),
    )
