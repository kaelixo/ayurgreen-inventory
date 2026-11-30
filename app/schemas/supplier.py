import uuid
from typing import Optional, List
from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field, field_validator

def normalize_text(val: str) -> str:
    return " ".join(val.strip().lower().split())

# ─── Supplier Schemas ───────────────────────────────────────────────────────

class SupplierCreate(BaseModel):
    code: str = Field(..., min_length=2, max_length=30)
    name: str = Field(..., min_length=2, max_length=150)
    contact_person: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    address: Optional[str] = None
    gst_number: Optional[str] = None
    pan_number: Optional[str] = None
    payment_terms_days: int = Field(default=30, ge=0, le=365)

    @field_validator("code")
    def validate_code(cls, v: str) -> str:
        return v.strip().upper()

class SupplierUpdate(BaseModel):
    name: Optional[str] = None
    contact_person: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    address: Optional[str] = None
    gst_number: Optional[str] = None
    payment_terms_days: Optional[int] = Field(default=None, ge=0, le=365)

class SupplierBlacklist(BaseModel):
    reason: str = Field(..., min_length=10)

class SupplierOut(BaseModel):
    id: uuid.UUID
    code: str
    name: str
    contact_person: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    gst_number: Optional[str] = None
    payment_terms_days: int
    is_active: bool
    is_blacklisted: bool
    blacklist_reason: Optional[str] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
