import uuid
from typing import List, Optional
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, and_
from fastapi import HTTPException, status
from app.models.category import Category
from app.models.product import Product
from app.models.audit import AuditHistory
from app.schemas.category import CategoryCreate, CategoryUpdate, CategoryOut, CategoryListResponse, normalize_text

async def get_categories_with_counts(
    db: AsyncSession,
    include_inactive: bool = False
) -> CategoryListResponse:
    # Query categories along with the count of active linked products
    stmt = (
        select(
            Category,
            func.count(Product.id).label("linked_products_count")
        )
        .outerjoin(Product, and_(Product.category_id == Category.id, Product.is_active == True))
        .group_by(Category.id)
        .order_by(Category.display_name.asc())
    )
    if not include_inactive:
        stmt = stmt.where(Category.is_active == True)

    results = (await db.execute(stmt)).all()
    
    items = []
    for cat, prod_count in results:
        cat_out = CategoryOut(
            id=cat.id,
            code=cat.code,
            display_name=cat.display_name,
            normalized_name=cat.normalized_name,
            description=cat.description,
            is_active=cat.is_active,
            created_at=cat.created_at,
            linked_products_count=prod_count
        )
        items.append(cat_out)

    return CategoryListResponse(total_count=len(items), items=items)

async def create_category(
    db: AsyncSession,
    data: CategoryCreate,
    user_id: uuid.UUID
) -> Category:
    norm_name = normalize_text(data.display_name)
    clean_code = data.code.strip().upper()

    # 1. Check code uniqueness — if only an inactive category holds this code, auto-assign the next free code
    existing_code = (await db.execute(
        select(Category).where(Category.code == clean_code)
    )).scalar_one_or_none()
    if existing_code:
        if not existing_code.is_active:
            existing_codes = set(
                (await db.execute(select(Category.code))).scalars().all()
            )
            idx = 1
            while f"C{idx:02d}" in existing_codes:
                idx += 1
            clean_code = f"C{idx:02d}"
        else:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Category with code '{clean_code}' already exists."
            )

    # 2. Check normalized name uniqueness (reactivate if previously deactivated)
    existing_name = (await db.execute(
        select(Category).where(Category.normalized_name == norm_name)
    )).scalar_one_or_none()
    if existing_name:
        if not existing_name.is_active:
            existing_name.is_active = True
            existing_name.display_name = data.display_name.strip()
            existing_name.description = data.description
            existing_name.updated_by = user_id
            db.add(AuditHistory(
                actor_id=user_id,
                action="REACTIVATE",
                entity_type="CATEGORY",
                entity_id=existing_name.id,
                after_state={"code": existing_name.code, "display_name": existing_name.display_name, "is_active": True}
            ))
            await db.commit()
            await db.refresh(existing_name)
            return existing_name
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Category with normalized name '{norm_name}' already exists (ID: {existing_name.code}). Whitespace or case variations are blocked."
        )

    new_cat = Category(
        code=clean_code,
        display_name=data.display_name.strip(),
        normalized_name=norm_name,
        description=data.description,
        is_active=True,
        created_by=user_id,
        updated_by=user_id
    )
    db.add(new_cat)
    await db.flush()

    # Log audit
    audit = AuditHistory(
        actor_id=user_id,
        action="CREATE",
        entity_type="CATEGORY",
        entity_id=new_cat.id,
        after_state={"code": new_cat.code, "display_name": new_cat.display_name}
    )
    db.add(audit)
    await db.commit()
    await db.refresh(new_cat)
    return new_cat

async def update_category(
    db: AsyncSession,
    category_id: uuid.UUID,
    data: CategoryUpdate,
    user_id: uuid.UUID
) -> Category:
    cat = (await db.execute(select(Category).where(Category.id == category_id))).scalar_one_or_none()
    if not cat:
        raise HTTPException(status_code=404, detail="Category not found.")

    before_state = {"display_name": cat.display_name, "is_active": cat.is_active}

    if data.display_name is not None:
        norm_name = normalize_text(data.display_name)
        if norm_name != cat.normalized_name:
            # Check collision
            existing = (await db.execute(
                select(Category).where(Category.normalized_name == norm_name, Category.id != cat.id)
            )).scalar_one_or_none()
            if existing:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Category name '{data.display_name}' conflicts with existing category '{existing.display_name}'."
                )
            cat.display_name = data.display_name.strip()
            cat.normalized_name = norm_name

    if data.description is not None:
        cat.description = data.description

    if data.is_active is not None:
        cat.is_active = data.is_active

    cat.updated_by = user_id
    
    audit = AuditHistory(
        actor_id=user_id,
        action="UPDATE",
        entity_type="CATEGORY",
        entity_id=cat.id,
        before_state=before_state,
        after_state={"display_name": cat.display_name, "is_active": cat.is_active}
    )
    db.add(audit)
    await db.commit()
    await db.refresh(cat)
    return cat

async def deactivate_category(
    db: AsyncSession,
    category_id: uuid.UUID,
    user_id: uuid.UUID
) -> Category:
    cat = (await db.execute(select(Category).where(Category.id == category_id))).scalar_one_or_none()
    if not cat:
        raise HTTPException(status_code=404, detail="Category not found.")

    # Check if category is referenced by active products
    prod_count = (await db.execute(
        select(func.count(Product.id)).where(Product.category_id == category_id, Product.is_active == True)
    )).scalar() or 0

    cat.is_active = False
    cat.updated_by = user_id
    
    audit = AuditHistory(
        actor_id=user_id,
        action="DEACTIVATE",
        entity_type="CATEGORY",
        entity_id=cat.id,
        before_state={"is_active": True, "linked_products_count": prod_count},
        after_state={"is_active": False}
    )
    db.add(audit)
    await db.commit()
    await db.refresh(cat)
    return cat
