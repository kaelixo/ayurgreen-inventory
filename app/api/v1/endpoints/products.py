import uuid
from typing import List, Optional
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.core.database import get_db
from app.api.dependencies import get_current_user, require_permission
from app.models.auth import User
from app.models.product import Product, LegacyProductMapping
from app.schemas.product import (
    ProductCreate,
    ProductUpdate,
    ProductOut,
    ProductCreateResponse,
    LegacyMappingCreate,
    LegacyMappingReview,
    LegacyMappingOut
)
from app.services.product_service import (
    create_product,
    get_products,
    add_legacy_mapping,
    review_legacy_mapping
)

router = APIRouter(prefix="/products", tags=["Product Master & Duplicates (Module 04)"])

@router.get("", response_model=List[ProductOut])
async def list_products(
    category_id: Optional[uuid.UUID] = Query(None),
    include_inactive: bool = Query(False),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    products = await get_products(db, category_id=category_id, include_inactive=include_inactive)
    return [ProductOut.model_validate(p) for p in products]

@router.post("", response_model=ProductCreateResponse, status_code=status.HTTP_201_CREATED)
async def add_product(
    data: ProductCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("products", "create"))
):
    return await create_product(db, data, current_user.id)

@router.post("/legacy-mappings", response_model=LegacyMappingOut, status_code=status.HTTP_201_CREATED)
async def create_legacy_mapping(
    data: LegacyMappingCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("products", "create"))
):
    mapping = await add_legacy_mapping(db, data)
    return LegacyMappingOut.model_validate(mapping)

@router.patch("/legacy-mappings/{mapping_id}/review", response_model=LegacyMappingOut)
async def review_legacy_mapping_endpoint(
    mapping_id: uuid.UUID,
    data: LegacyMappingReview,
    db: AsyncSession = Depends(get_db),
    manager: User = Depends(require_permission("products", "approve"))
):
    mapping = await review_legacy_mapping(db, mapping_id, data, manager.id)
    return LegacyMappingOut.model_validate(mapping)

@router.get("/legacy-mappings/unresolved", response_model=List[LegacyMappingOut])
async def list_unresolved_legacy_mappings(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    result = await db.execute(select(LegacyProductMapping).where(LegacyProductMapping.status == "PENDING"))
    return [LegacyMappingOut.model_validate(m) for m in result.scalars().all()]
