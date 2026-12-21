import uuid
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.api.dependencies import get_current_user, require_permission
from app.models.audit import AuditHistory
from app.models.auth import User
from app.models.category import Category
from app.models.product import Product
from app.schemas.category import CategoryCreate, CategoryUpdate, CategoryOut, CategoryListResponse
from app.services.category_service import (
    get_categories_with_counts,
    create_category,
    update_category,
    deactivate_category
)

router = APIRouter(prefix="/categories", tags=["Categories (Module 02)"])

@router.get("", response_model=CategoryListResponse)
async def list_categories(
    include_inactive: bool = Query(False, description="Include deactivated categories"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    return await get_categories_with_counts(db, include_inactive=include_inactive)

@router.post("", response_model=CategoryOut, status_code=status.HTTP_201_CREATED)
async def add_category(
    data: CategoryCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("categories", "create"))
):
    cat = await create_category(db, data, current_user.id)
    return CategoryOut(
        id=cat.id,
        code=cat.code,
        display_name=cat.display_name,
        normalized_name=cat.normalized_name,
        description=cat.description,
        is_active=cat.is_active,
        created_at=cat.created_at,
        linked_products_count=0
    )

@router.patch("/{category_id}", response_model=CategoryOut)
async def edit_category(
    category_id: uuid.UUID,
    data: CategoryUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("categories", "edit_draft"))
):
    cat = await update_category(db, category_id, data, current_user.id)
    return CategoryOut(
        id=cat.id,
        code=cat.code,
        display_name=cat.display_name,
        normalized_name=cat.normalized_name,
        description=cat.description,
        is_active=cat.is_active,
        created_at=cat.created_at,
        linked_products_count=len([p for p in cat.products if p.is_active]) if cat.products else 0
    )

@router.post("/{category_id}/deactivate", response_model=CategoryOut)
async def deactivate_category_endpoint(
    category_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("categories", "deactivate"))
):
    cat = await deactivate_category(db, category_id, current_user.id)
    return CategoryOut(
        id=cat.id,
        code=cat.code,
        display_name=cat.display_name,
        normalized_name=cat.normalized_name,
        description=cat.description,
        is_active=cat.is_active,
        created_at=cat.created_at,
        linked_products_count=len([p for p in cat.products if p.is_active]) if cat.products else 0
    )


@router.delete("/{category_id}")
async def delete_or_deactivate_category(
    category_id: uuid.UUID,
    force: bool = Query(False),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("categories", "deactivate")),
):
    """Delete an unused category permanently, or deactivate it when linked products exist (with force=true)."""
    cat = (await db.execute(select(Category).where(Category.id == category_id))).scalar_one_or_none()
    if not cat:
        raise HTTPException(status_code=404, detail="Category not found.")

    active_count = (
        await db.execute(
            select(func.count(Product.id)).where(Product.category_id == category_id, Product.is_active == True)
        )
    ).scalar() or 0
    total_count = (
        await db.execute(
            select(func.count(Product.id)).where(Product.category_id == category_id)
        )
    ).scalar() or 0

    if active_count > 0 and not force:
        raise HTTPException(
            status_code=409,
            detail=f"Cannot delete category '{cat.display_name}' ({cat.code}) because {active_count} active product(s) are linked to it.",
        )

    if total_count == 0:
        await db.delete(cat)
        db.add(AuditHistory(
            actor_id=current_user.id,
            action="DELETE_CATEGORY",
            entity_type="CATEGORY",
            entity_id=category_id,
            after_state={"code": cat.code, "display_name": cat.display_name, "deleted": True},
        ))
        await db.commit()
        return {
            "id": str(category_id),
            "code": cat.code,
            "deleted": True,
            "message": f"Category '{cat.code} · {cat.display_name}' deleted.",
        }

    cat.is_active = False
    cat.updated_by = current_user.id
    db.add(AuditHistory(
        actor_id=current_user.id,
        action="DEACTIVATE",
        entity_type="CATEGORY",
        entity_id=category_id,
        before_state={"is_active": True, "linked_products_count": active_count},
        after_state={"is_active": False},
    ))
    await db.commit()
    return {
        "id": str(category_id),
        "code": cat.code,
        "deleted": False,
        "message": f"Category '{cat.code} · {cat.display_name}' deactivated (linked product history retained).",
    }
