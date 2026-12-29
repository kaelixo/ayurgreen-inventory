import uuid
from decimal import Decimal
from typing import Optional, List
from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field, field_validator
from app.schemas.category import CategoryOut
from app.schemas.unit import UnitMasterOut

class ProductCreate(BaseModel):
    sku: str = Field(..., min_length=2, max_length=50)
    name: str = Field(..., min_length=2, max_length=150)
    brand: Optional[str] = None
    description: Optional[str] = None
    category_id: uuid.UUID
    
    pack_size: Decimal = Field(..., gt=Decimal("0.0000"))
    net_content_unit_id: uuid.UUID
    stock_unit_id: uuid.UUID
    
    is_batch_tracked: bool = True
    is_expiry_tracked: bool = True
    reorder_level: Decimal = Decimal("0.0000")
    default_purchase_cost: Optional[Decimal] = Field(default=None, ge=Decimal("0.00"))
    default_selling_price: Optional[Decimal] = Field(default=None, ge=Decimal("0.00"))
    tax_code: Optional[str] = "GST_5"

    @field_validator("sku")
    def validate_sku(cls, v: str) -> str:
        cleaned = v.strip().upper()
        if not cleaned:
            raise ValueError("SKU cannot be empty")
        return cleaned

class ProductUpdate(BaseModel):
    name: Optional[str] = None
    brand: Optional[str] = None
    description: Optional[str] = None
    category_id: Optional[uuid.UUID] = None
    pack_size: Optional[Decimal] = Field(default=None, gt=Decimal("0.0000"))
    net_content_unit_id: Optional[uuid.UUID] = None
    stock_unit_id: Optional[uuid.UUID] = None
    is_batch_tracked: Optional[bool] = None
    is_expiry_tracked: Optional[bool] = None
    reorder_level: Optional[Decimal] = None
    default_purchase_cost: Optional[Decimal] = Field(default=None, ge=Decimal("0.00"))
    default_selling_price: Optional[Decimal] = Field(default=None, ge=Decimal("0.00"))
    tax_code: Optional[str] = None
    is_active: Optional[bool] = None

class ProductOut(BaseModel):
    id: uuid.UUID
    sku: str
    name: str
    normalized_name: str
    brand: Optional[str] = None
    description: Optional[str] = None
    category_id: uuid.UUID
    pack_size: Decimal
    net_content_unit_id: uuid.UUID
    stock_unit_id: uuid.UUID
    is_active: bool
    is_batch_tracked: bool
    is_expiry_tracked: bool
    reorder_level: Decimal
    default_purchase_cost: Optional[Decimal] = None
    default_selling_price: Optional[Decimal] = None
    tax_code: Optional[str] = None
    duplicate_review_status: str
    created_at: datetime

    category: Optional[CategoryOut] = None
    net_content_unit: Optional[UnitMasterOut] = None
    stock_unit: Optional[UnitMasterOut] = None

    model_config = ConfigDict(from_attributes=True)

class DuplicateCandidate(BaseModel):
    id: uuid.UUID
    sku: str
    name: str
    pack_size: Decimal
    category_name: str
    similarity_score: float
    reason: str

class ProductCreateResponse(BaseModel):
    product: ProductOut
    warnings: List[str] = []
    potential_duplicates: List[DuplicateCandidate] = []

class LegacyMappingCreate(BaseModel):
    source_system: str
    legacy_item_id: str
    legacy_name: str
    canonical_product_id: Optional[uuid.UUID] = None

class LegacyMappingReview(BaseModel):
    status: str = Field(..., pattern="^(APPROVED|REJECTED)$")
    canonical_product_id: Optional[uuid.UUID] = None
    evidence: Optional[str] = None

class LegacyMappingOut(BaseModel):
    id: uuid.UUID
    source_system: str
    legacy_item_id: str
    legacy_name: str
    canonical_product_id: Optional[uuid.UUID] = None
    status: str
    reviewer_id: Optional[uuid.UUID] = None
    evidence: Optional[str] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
