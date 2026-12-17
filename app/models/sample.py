import uuid
from decimal import Decimal
from typing import Optional
from datetime import datetime, timezone
from sqlalchemy import String, Integer, ForeignKey, Uuid, Numeric, Text, DateTime
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class StaffSampleQuota(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Per-user limit on how many sample products a staff member can take."""
    __tablename__ = "staff_sample_quotas"

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id"), unique=True, nullable=False, index=True
    )
    sample_limit: Mapped[int] = mapped_column(Integer, default=5, nullable=False)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id"), nullable=True
    )


class StaffSampleIssue(Base, UUIDPrimaryKeyMixin):
    """Immutable log of sample products billed/issued to staff from stock."""
    __tablename__ = "staff_sample_issues"

    bill_number: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    staff_user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id"), nullable=False, index=True
    )
    staff_name: Mapped[str] = mapped_column(String(150), nullable=False)

    product_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("products.id"), nullable=False
    )
    sku: Mapped[str] = mapped_column(String(50), nullable=False)
    product_name: Mapped[str] = mapped_column(String(150), nullable=False)
    batch_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("batches.id"), nullable=True
    )

    quantity: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    source: Mapped[str] = mapped_column(String(30), default="BILLING", nullable=False)
    # BILLING | STOCK_OUT
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    issued_by: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
