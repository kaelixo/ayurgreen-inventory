import uuid
from decimal import Decimal
from typing import List, Optional, Tuple
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_
from fastapi import HTTPException, status

from app.models.product import Product, LegacyProductMapping
from app.models.category import Category
from app.models.unit import UnitMaster
from app.models.audit import AuditHistory
from app.schemas.product import (
    ProductCreate,
    ProductUpdate,
    ProductOut,
    ProductCreateResponse,
    DuplicateCandidate,
    LegacyMappingCreate,
    LegacyMappingReview
)
from app.services.duplicate_detector import find_similar_products, normalize_text
from app.services.unit_service import validate_quantity_precision

async def create_product(
    db: AsyncSession,
    data: ProductCreate,
    user_id: uuid.UUID
) -> ProductCreateResponse:
    clean_sku = data.sku.strip().upper()
    norm_name = normalize_text(data.name)

    # 1. Check SKU Uniqueness in DB
    existing_sku = (await db.execute(
        select(Product).where(Product.sku == clean_sku)
    )).scalar_one_or_none()
    if existing_sku:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Product with SKU '{clean_sku}' already exists (Name: '{existing_sku.name}')."
        )

    # 2. Check Category is active
    category = (await db.execute(
        select(Category).where(Category.id == data.category_id)
    )).scalar_one_or_none()
    if not category:
        raise HTTPException(status_code=404, detail="Category not found.")
    if not category.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Category '{category.display_name}' is deactivated. Choose an active category."
        )

    # 3. Check Units
    net_unit = (await db.execute(select(UnitMaster).where(UnitMaster.id == data.net_content_unit_id))).scalar_one_or_none()
    stock_unit = (await db.execute(select(UnitMaster).where(UnitMaster.id == data.stock_unit_id))).scalar_one_or_none()
    if not net_unit or not stock_unit:
        raise HTTPException(status_code=404, detail="Net content unit or Stock unit not found.")
    
    # 4. Check for Similar Products / Duplicate Warning
    all_products = (await db.execute(select(Product))).scalars().all()
    potential_duplicates = find_similar_products(data.name, data.pack_size, list(all_products))

    warnings = []
    review_status = "CLEAN"
    if potential_duplicates:
        warnings.append(
            f"Found {len(potential_duplicates)} similar product(s) in system. Please verify if this is an intentional variant."
        )
        # If high match on name and exact same pack size, flag review status
        if any(c.similarity_score >= 0.85 and "Identical pack size" in c.reason for c in potential_duplicates):
            review_status = "REVIEW_REQUIRED"
            warnings.append("High similarity with identical pack size detected: marked as REVIEW_REQUIRED.")

    # 5. Create Product
    product = Product(
        sku=clean_sku,
        name=data.name.strip(),
        normalized_name=norm_name,
        brand=data.brand.strip() if data.brand else None,
        description=data.description,
        category_id=data.category_id,
        pack_size=data.pack_size,
        net_content_unit_id=data.net_content_unit_id,
        stock_unit_id=data.stock_unit_id,
        is_active=True,
        is_batch_tracked=data.is_batch_tracked,
        is_expiry_tracked=data.is_expiry_tracked,
        reorder_level=data.reorder_level,
        default_selling_price=data.default_selling_price,
        tax_code=data.tax_code,
        duplicate_review_status=review_status
    )
    db.add(product)
    await db.flush()

    # 6. Audit Trail
    audit = AuditHistory(
        actor_id=user_id,
        action="CREATE",
        entity_type="PRODUCT",
        entity_id=product.id,
        after_state={"sku": product.sku, "name": product.name, "pack_size": str(product.pack_size)}
    )
    db.add(audit)
    await db.commit()
    await db.refresh(product)

    product_out = ProductOut.model_validate(product)
    return ProductCreateResponse(
        product=product_out,
        warnings=warnings,
        potential_duplicates=potential_duplicates
    )

async def get_products(
    db: AsyncSession,
    category_id: Optional[uuid.UUID] = None,
    include_inactive: bool = False
) -> List[Product]:
    stmt = select(Product)
    if not include_inactive:
        stmt = stmt.where(Product.is_active == True)
    if category_id:
        stmt = stmt.where(Product.category_id == category_id)
    
    stmt = stmt.order_by(Product.name.asc())
    result = await db.execute(stmt)
    return list(result.scalars().all())

async def add_legacy_mapping(
    db: AsyncSession,
    data: LegacyMappingCreate
) -> LegacyProductMapping:
    # Check duplicate legacy ID
    existing = (await db.execute(
        select(LegacyProductMapping).where(
            LegacyProductMapping.source_system == data.source_system,
            LegacyProductMapping.legacy_item_id == data.legacy_item_id
        )
    )).scalar_one_or_none()
    if existing:
        raise HTTPException(
            status_code=409,
            detail=f"Legacy mapping for '{data.source_system}' ID '{data.legacy_item_id}' already exists."
        )

    mapping = LegacyProductMapping(
        source_system=data.source_system,
        legacy_item_id=data.legacy_item_id,
        legacy_name=data.legacy_name,
        canonical_product_id=data.canonical_product_id,
        status="PENDING" if not data.canonical_product_id else "APPROVED"
    )
    db.add(mapping)
    await db.commit()
    await db.refresh(mapping)
    return mapping

async def review_legacy_mapping(
    db: AsyncSession,
    mapping_id: uuid.UUID,
    data: LegacyMappingReview,
    reviewer_id: uuid.UUID
) -> LegacyProductMapping:
    mapping = (await db.execute(
        select(LegacyProductMapping).where(LegacyProductMapping.id == mapping_id)
    )).scalar_one_or_none()
    if not mapping:
        raise HTTPException(status_code=404, detail="Legacy mapping not found.")

    if data.status == "APPROVED" and not data.canonical_product_id and not mapping.canonical_product_id:
        raise HTTPException(
            status_code=400,
            detail="Cannot approve legacy mapping without a canonical product assigned."
        )

    if data.canonical_product_id:
        mapping.canonical_product_id = data.canonical_product_id
    
    mapping.status = data.status
    mapping.reviewer_id = reviewer_id
    mapping.evidence = data.evidence

    await db.commit()
    await db.refresh(mapping)
    return mapping
