import uuid
from decimal import Decimal
from typing import Optional
from sqlalchemy import String, Boolean, ForeignKey, Uuid, Integer, Numeric
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

class UnitMaster(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "unit_masters"

    code: Mapped[str] = mapped_column(String(20), unique=True, index=True, nullable=False) # PACK, KG, G, PCS, CARTON
    name: Mapped[str] = mapped_column(String(50), nullable=False)
    dimension: Mapped[str] = mapped_column(String(20), nullable=False) # COUNT, WEIGHT, VOLUME
    precision: Mapped[int] = mapped_column(Integer, default=0, nullable=False) # 0 for pack, 3 for kg/weight
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

class PurchaseConversion(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "purchase_conversions"

    purchase_unit_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("unit_masters.id"), nullable=False)
    base_stock_unit_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("unit_masters.id"), nullable=False)
    product_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), ForeignKey("products.id"), nullable=True)
    conversion_factor: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False) # e.g. 1 CARTON = 24 PACKS
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    purchase_unit: Mapped[UnitMaster] = relationship("UnitMaster", foreign_keys=[purchase_unit_id], lazy="selectin")
    base_stock_unit: Mapped[UnitMaster] = relationship("UnitMaster", foreign_keys=[base_stock_unit_id], lazy="selectin")
