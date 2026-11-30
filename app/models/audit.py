import uuid
from typing import Optional, Any
from sqlalchemy import String, Text, ForeignKey, Uuid, JSON
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

class AuditHistory(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "audit_histories"

    actor_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id"), nullable=False)
    action: Mapped[str] = mapped_column(String(50), nullable=False) # CREATE, UPDATE, APPROVE, DEACTIVATE, POST
    entity_type: Mapped[str] = mapped_column(String(50), nullable=False) # CATEGORY, UNIT, PRODUCT, PRICE
    entity_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    
    before_state: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True)
    after_state: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True)
    
    source_reference: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    correlation_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
