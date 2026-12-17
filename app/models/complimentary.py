import uuid
from decimal import Decimal
from typing import Optional
from datetime import datetime, timezone
from sqlalchemy import String, ForeignKey, Uuid, Numeric, Text, DateTime
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base, UUIDPrimaryKeyMixin


class ComplimentaryGiftIssue(Base, UUIDPrimaryKeyMixin):
    """Immutable log of complimentary gift products (₹0 free) issued to customers or drivers C/O staff."""
    __tablename__ = "complimentary_gift_issues"

    bill_number: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    recipient_type: Mapped[str] = mapped_column(String(20), nullable=False)
    # CUSTOMER | DRIVER
    recipient_name: Mapped[str] = mapped_column(String(150), nullable=False)
    recipient_ref: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)

    care_of_staff_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id"), nullable=False, index=True
    )
    care_of_staff_name: Mapped[str] = mapped_column(String(150), nullable=False)

    product_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("products.id"), nullable=False
    )
    sku: Mapped[str] = mapped_column(String(50), nullable=False)
    product_name: Mapped[str] = mapped_column(String(150), nullable=False)
    batch_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("batches.id"), nullable=True
    )

    quantity: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    issued_by: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
