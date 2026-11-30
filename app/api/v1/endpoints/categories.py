import uuid
from typing import Optional
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.api.dependencies import get_current_user, require_permission
from app.models.auth import User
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
