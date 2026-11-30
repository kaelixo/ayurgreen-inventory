import uuid
from decimal import Decimal
from typing import List
from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.core.database import get_db
from app.api.dependencies import get_current_user, require_permission
from app.models.auth import User
from app.models.unit import UnitMaster, PurchaseConversion
from app.schemas.unit import (
    UnitMasterCreate,
    UnitMasterOut,
    PurchaseConversionCreate,
    PurchaseConversionOut,
    ConversionCalculateRequest,
    ConversionCalculateResponse
)
from app.services.unit_service import (
    create_unit,
    get_all_units,
    create_purchase_conversion,
    calculate_conversion
)

router = APIRouter(prefix="/units", tags=["Units & Conversions (Module 03)"])

@router.get("", response_model=List[UnitMasterOut])
async def list_units(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    return await get_all_units(db)

@router.post("", response_model=UnitMasterOut, status_code=status.HTTP_201_CREATED)
async def add_unit(
    data: UnitMasterCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("units", "create"))
):
    return await create_unit(db, data)

@router.post("/conversions", response_model=PurchaseConversionOut, status_code=status.HTTP_201_CREATED)
async def add_conversion(
    data: PurchaseConversionCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("units", "create"))
):
    return await create_purchase_conversion(db, data)

@router.post("/calculate-conversion", response_model=ConversionCalculateResponse)
async def calculate_stock_conversion(
    payload: ConversionCalculateRequest,
    current_user: User = Depends(get_current_user)
):
    result_qty = calculate_conversion(
        payload.entered_quantity,
        payload.conversion_factor,
        payload.stock_unit_precision
    )
    return ConversionCalculateResponse(
        entered_quantity=payload.entered_quantity,
        conversion_factor=payload.conversion_factor,
        resulting_base_stock_quantity=result_qty
    )
