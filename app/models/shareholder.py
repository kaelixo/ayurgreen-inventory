import uuid
from decimal import Decimal
from typing import Optional

from sqlalchemy import Boolean, ForeignKey, Numeric, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class Shareholder(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """
    Company shareholder record managed by Super Admin.
    Each shareholder has a linked login user account (role: SHAREHOLDER),
    total investment amount, share percentage (used to divide total paid sales),
    and a Super Admin-controlled dashboard visibility permission flag.
    """
    __tablename__ = "shareholders"

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id"), unique=True, nullable=False, index=True
    )
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    email: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    phone: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)

    investment_amount: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), default=Decimal("0.00"), nullable=False
    )
    share_percent: Mapped[Decimal] = mapped_column(
        Numeric(7, 4), default=Decimal("0.0000"), nullable=False
    )

    # Controlled strictly by Super Admin
    can_view_dashboard: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
