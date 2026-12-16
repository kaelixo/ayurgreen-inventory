from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class CashBill(Base, TimestampMixin):
    __tablename__ = "cash_bills"

    id: Mapped[str] = mapped_column(String(37), primary_key=True)
    details: Mapped[dict[str, Any]] = mapped_column(JSON)
    payment_method: Mapped[str | None] = mapped_column(String(10))
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
