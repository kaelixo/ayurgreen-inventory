import uuid
from decimal import Decimal
from typing import Optional, List
from sqlalchemy import String, Boolean, ForeignKey, Uuid, Numeric, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.category import Category
from app.models.unit import UnitMaster

class Product(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "products"

    sku: Mapped[str] = mapped_column(String(50), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(150), index=True, nullable=False)
    brand: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    category_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("categories.id"), nullable=False)
    
    pack_size: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False) # e.g. 80.0000 or 100.0000
    net_content_unit_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("unit_masters.id"), nullable=False) # e.g. G, KG, ML
    stock_unit_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("unit_masters.id"), nullable=False) # e.g. PACK
    
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_batch_tracked: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_expiry_tracked: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    
    reorder_level: Mapped[Decimal] = mapped_column(Numeric(12, 4), default=Decimal("0.0000"), nullable=False)
    default_purchase_cost: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 2), nullable=True)
    default_selling_price: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 2), nullable=True)
    tax_code: Mapped[Optional[str]] = mapped_column(String(20), nullable=True) # e.g. GST_0, GST_5, GST_12, GST_18
    
    # Review statuses: CLEAN, REVIEW_REQUIRED, APPROVED
    duplicate_review_status: Mapped[str] = mapped_column(String(30), default="CLEAN", nullable=False)

    category: Mapped[Category] = relationship("Category", back_populates="products", lazy="selectin")
    net_content_unit: Mapped[UnitMaster] = relationship("UnitMaster", foreign_keys=[net_content_unit_id], lazy="selectin")
    stock_unit: Mapped[UnitMaster] = relationship("UnitMaster", foreign_keys=[stock_unit_id], lazy="selectin")
    
    legacy_mappings: Mapped[List["LegacyProductMapping"]] = relationship("LegacyProductMapping", back_populates="canonical_product")

class LegacyProductMapping(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "legacy_product_mappings"

    source_system: Mapped[str] = mapped_column(String(50), nullable=False) # e.g. "Winsys", "Legacy_Excel"
    legacy_item_id: Mapped[str] = mapped_column(String(100), nullable=False)
    legacy_name: Mapped[str] = mapped_column(String(200), nullable=False)
    
    canonical_product_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), ForeignKey("products.id"), nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="PENDING", nullable=False) # PENDING, APPROVED, REJECTED
    reviewer_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id"), nullable=True)
    evidence: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    canonical_product: Mapped[Optional[Product]] = relationship("Product", back_populates="legacy_mappings")

    __table_args__ = (
        UniqueConstraint("source_system", "legacy_item_id", name="uq_legacy_source_item"),
    )
