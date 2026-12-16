import uuid
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Body, Depends, File, Query, UploadFile, status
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
from app.services.pdf_import_service import parse_products_pdf, commit_pdf_import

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


@router.post("/import-pdf/preview")
async def preview_products_pdf_import(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("products", "create"))
):
    """Parse an uploaded PDF containing products, stock quantities, prices, and barcodes for review."""
    pdf_bytes = await file.read()
    return await parse_products_pdf(db, pdf_bytes, file.filename or "products.pdf")


@router.post("/import-pdf/commit")
async def commit_products_pdf_import(
    payload: Dict[str, Any] = Body(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("products", "create"))
):
    """Create/update products, opening stock batches, approved prices, and barcode mappings from reviewed PDF rows."""
    rows = payload.get("rows") or []
    return await commit_pdf_import(db, rows, current_user.id)
