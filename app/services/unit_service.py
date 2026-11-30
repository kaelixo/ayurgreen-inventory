import uuid
from decimal import Decimal, ROUND_HALF_UP
from typing import List, Optional
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from fastapi import HTTPException, status
from app.models.unit import UnitMaster, PurchaseConversion
from app.schemas.unit import (
    UnitMasterCreate,
    PurchaseConversionCreate,
    ConversionCalculateRequest,
    ConversionCalculateResponse
)

async def create_unit(db: AsyncSession, data: UnitMasterCreate) -> UnitMaster:
    code = data.code.strip().upper()
    existing = (await db.execute(select(UnitMaster).where(UnitMaster.code == code))).scalar_one_or_none()
    if existing:
        raise HTTPException(status_code=409, detail=f"Unit with code '{code}' already exists.")
    
    unit = UnitMaster(
        code=code,
        name=data.name.strip(),
        dimension=data.dimension,
        precision=data.precision,
        is_active=True
    )
    db.add(unit)
    await db.commit()
    await db.refresh(unit)
    return unit

async def get_all_units(db: AsyncSession) -> List[UnitMaster]:
    result = await db.execute(select(UnitMaster).order_by(UnitMaster.code.asc()))
    return list(result.scalars().all())

async def validate_quantity_precision(quantity: Decimal, unit: UnitMaster):
    """
    Validates whether quantity respects unit precision.
    For example: PACK has precision 0 (must be whole number).
    Fractional values like 1.5 PACK are strictly rejected.
    """
    if unit.precision == 0:
        if quantity != quantity.to_integral_value():
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Unit '{unit.code}' does not allow fractional quantities. Received: {quantity}"
            )
    else:
        # Check that decimal places do not exceed permitted precision
        quantized = quantity.quantize(Decimal(f"1e-{unit.precision}"), rounding=ROUND_HALF_UP)
        if quantity != quantized:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Unit '{unit.code}' allows max {unit.precision} decimal places. Received: {quantity}"
            )

async def create_purchase_conversion(
    db: AsyncSession,
    data: PurchaseConversionCreate
) -> PurchaseConversion:
    # Verify units exist
    p_unit = (await db.execute(select(UnitMaster).where(UnitMaster.id == data.purchase_unit_id))).scalar_one_or_none()
    b_unit = (await db.execute(select(UnitMaster).where(UnitMaster.id == data.base_stock_unit_id))).scalar_one_or_none()
    if not p_unit or not b_unit:
        raise HTTPException(status_code=404, detail="Purchase unit or Base stock unit not found.")

    conversion = PurchaseConversion(
        purchase_unit_id=data.purchase_unit_id,
        base_stock_unit_id=data.base_stock_unit_id,
        product_id=data.product_id,
        conversion_factor=data.conversion_factor,
        is_active=True
    )
    db.add(conversion)
    await db.commit()
    await db.refresh(conversion)
    return conversion

def calculate_conversion(
    entered_quantity: Decimal,
    factor: Decimal,
    base_unit_precision: int = 0
) -> Decimal:
    """
    Calculates base stock quantity: entered_quantity * factor.
    e.g. 3 cartons * 24 packs = 72 packs.
    """
    base_qty = entered_quantity * factor
    if base_unit_precision == 0:
        if base_qty != base_qty.to_integral_value():
            raise HTTPException(
                status_code=422,
                detail=f"Conversion resulted in fractional base stock packs: {base_qty}. Must be whole pack."
            )
        return Decimal(int(base_qty))
    return base_qty.quantize(Decimal(f"1e-{base_unit_precision}"), rounding=ROUND_HALF_UP)
