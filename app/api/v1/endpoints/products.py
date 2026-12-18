import uuid
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Body, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import delete, func, select

from decimal import Decimal
from app.core.database import get_db
from app.api.dependencies import get_current_user, require_permission
from app.models.audit import AuditHistory
from app.models.auth import User
from app.models.batch import BarcodeMap, Batch
from app.models.ledger import StockBalance, StockMovement
from app.models.product import Product, LegacyProductMapping
from app.services.ledger_service import post_stock_movement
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
from app.services.duplicate_detector import normalize_text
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


@router.patch("/{product_id}", response_model=ProductOut)
async def update_product(
    product_id: uuid.UUID,
    data: ProductUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("products", "create")),
):
    """Update product master metadata (name, category, brand, reorder level, tax code, description)."""
    prod = (await db.execute(select(Product).where(Product.id == product_id))).scalar_one_or_none()
    if not prod:
        raise HTTPException(status_code=404, detail="Product not found.")

    changes = data.model_dump(exclude_unset=True)
    for field, val in changes.items():
        setattr(prod, field, val)
    if "name" in changes and changes["name"]:
        prod.normalized_name = normalize_text(changes["name"])

    db.add(AuditHistory(
        actor_id=current_user.id,
        action="UPDATE_PRODUCT",
        entity_type="PRODUCT",
        entity_id=product_id,
        after_state={"sku": prod.sku, "changes": {k: str(v) for k, v in changes.items()}},
    ))
    await db.commit()
    await db.refresh(prod)
    return ProductOut.model_validate(prod)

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


@router.delete("/{product_id}")
async def delete_or_retire_product(
    product_id: uuid.UUID,
    force: bool = Query(False),
    db: AsyncSession = Depends(get_db),
    manager: User = Depends(require_permission("products", "approve")),
):
    """Delete an unused product permanently, or retire it (optionally force-clearing remaining stock)."""
    prod = (await db.execute(select(Product).where(Product.id == product_id))).scalar_one_or_none()
    if not prod:
        raise HTTPException(status_code=404, detail="Product not found.")

    balances = (
        await db.execute(
            select(StockBalance).where(StockBalance.product_id == product_id, StockBalance.quantity > 0)
        )
    ).scalars().all()
    on_hand = sum((float(b.quantity) for b in balances), 0.0)

    if on_hand > 0 and not force:
        raise HTTPException(
            status_code=409,
            detail=f"Cannot delete '{prod.name}' ({prod.sku}) because {on_hand:g} units are still in stock.",
        )

    cleared_units = 0.0
    if on_hand > 0 and force:
        for bal in balances:
            qty = bal.quantity
            cleared_units += float(qty)
            clr_id = uuid.uuid4()
            await post_stock_movement(
                db,
                idempotency_key=f"FORCE-RETIRE-{product_id}-{bal.batch_id}-{clr_id}",
                document_type="STOCK_CLEAR_RETIRE",
                source_id=clr_id,
                source_line_id=clr_id,
                product_id=product_id,
                batch_id=bal.batch_id,
                condition=bal.condition,
                location=bal.location,
                quantity_delta=-qty,
                unit_cost=Decimal("0.00"),
                user_id=manager.id,
            )

    has_batches = (
        await db.execute(select(func.count(Batch.id)).where(Batch.product_id == product_id))
    ).scalar() or 0
    has_mvts = (
        await db.execute(select(func.count(StockMovement.id)).where(StockMovement.product_id == product_id))
    ).scalar() or 0

    if has_batches == 0 and has_mvts == 0 and cleared_units == 0:
        await db.execute(delete(BarcodeMap).where(BarcodeMap.product_id == product_id))
        await db.execute(delete(LegacyProductMapping).where(LegacyProductMapping.canonical_product_id == product_id))
        await db.delete(prod)
        db.add(AuditHistory(
            actor_id=manager.id,
            action="DELETE_PRODUCT",
            entity_type="PRODUCT",
            entity_id=product_id,
            after_state={"sku": prod.sku, "name": prod.name, "deleted": True},
        ))
        await db.commit()
        return {"id": str(product_id), "sku": prod.sku, "deleted": True, "message": f"Product '{prod.name}' deleted."}

    prod.is_active = False
    db.add(AuditHistory(
        actor_id=manager.id,
        action="FORCE_RETIRE_PRODUCT" if cleared_units > 0 else "RETIRE_PRODUCT",
        entity_type="PRODUCT",
        entity_id=product_id,
        after_state={"sku": prod.sku, "name": prod.name, "is_active": False, "cleared_units": cleared_units},
    ))
    await db.commit()
    msg = (
        f"Cleared {cleared_units:g} units in stock and retired '{prod.name}'."
        if cleared_units > 0
        else f"Product '{prod.name}' retired (transaction history retained)."
    )
    return {"id": str(product_id), "sku": prod.sku, "deleted": False, "cleared_units": cleared_units, "message": msg}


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
