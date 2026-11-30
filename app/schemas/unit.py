import uuid
from decimal import Decimal
from typing import Optional, List
from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field

class UnitMasterCreate(BaseModel):
    code: str = Field(..., min_length=1, max_length=20) # e.g. PACK, KG, G, PCS, CARTON
    name: str = Field(..., min_length=1, max_length=50)
    dimension: str = Field(..., pattern="^(COUNT|WEIGHT|VOLUME)$")
    precision: int = Field(default=0, ge=0, le=4)

class UnitMasterOut(BaseModel):
    id: uuid.UUID
    code: str
    name: str
    dimension: str
    precision: int
    is_active: bool
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)

class PurchaseConversionCreate(BaseModel):
    purchase_unit_id: uuid.UUID
    base_stock_unit_id: uuid.UUID
    product_id: Optional[uuid.UUID] = None
    conversion_factor: Decimal = Field(..., gt=Decimal("0.0000"))

class PurchaseConversionOut(BaseModel):
    id: uuid.UUID
    purchase_unit_id: uuid.UUID
    base_stock_unit_id: uuid.UUID
    product_id: Optional[uuid.UUID] = None
    conversion_factor: Decimal
    is_active: bool
    purchase_unit: Optional[UnitMasterOut] = None
    base_stock_unit: Optional[UnitMasterOut] = None

    model_config = ConfigDict(from_attributes=True)

class ConversionCalculateRequest(BaseModel):
    entered_quantity: Decimal
    conversion_factor: Decimal
    stock_unit_precision: int = 0

class ConversionCalculateResponse(BaseModel):
    entered_quantity: Decimal
    conversion_factor: Decimal
    resulting_base_stock_quantity: Decimal
