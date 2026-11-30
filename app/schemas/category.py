import uuid
from typing import Optional, List
from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field, field_validator

def normalize_text(val: str) -> str:
    return " ".join(val.strip().lower().split())

class CategoryCreate(BaseModel):
    code: str = Field(..., min_length=2, max_length=50)
    display_name: str = Field(..., min_length=2, max_length=100)
    description: Optional[str] = None

    @field_validator("display_name")
    def validate_name(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Category name cannot be empty or whitespace only")
        return cleaned

class CategoryUpdate(BaseModel):
    display_name: Optional[str] = None
    description: Optional[str] = None
    is_active: Optional[bool] = None

    @field_validator("display_name")
    def validate_name(cls, v: Optional[str]) -> Optional[str]:
        if v is not None:
            cleaned = v.strip()
            if not cleaned:
                raise ValueError("Category name cannot be empty")
            return cleaned
        return v

class CategoryOut(BaseModel):
    id: uuid.UUID
    code: str
    display_name: str
    normalized_name: str
    description: Optional[str] = None
    is_active: bool
    created_at: datetime
    linked_products_count: int = 0

    model_config = ConfigDict(from_attributes=True)

class CategoryListResponse(BaseModel):
    total_count: int
    items: List[CategoryOut]
