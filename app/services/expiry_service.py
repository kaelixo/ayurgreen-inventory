from app.core.clock import local_today
import uuid
from decimal import Decimal
from typing import List, Optional
from datetime import date, datetime, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_

from app.models.product import Product
from app.models.batch import Batch, PriceVersion
from app.models.ledger import StockBalance
from app.schemas.stock_control import (
    BatchAvailabilityOut,
    ProductAvailabilityOut,
    ExpiryAlertOut
)

async def get_product_availability(
    db: AsyncSession,
    product_id: uuid.UUID
) -> ProductAvailabilityOut:
    """
    MODULE 15 — Batch Availability & Expiry Status
    Calculates physical on-hand vs saleable available:
    - Blocked: condition in ('QUARANTINED', 'DAMAGED') or expiry_date < today
    - Saleable: AVAILABLE condition and unexpired and has approved price
    """
    product = (await db.execute(select(Product).where(Product.id == product_id))).scalar_one_or_none()
    if not product:
        raise ValueError("Product not found")

    today = local_today()

    # Query all balances for this product
    balances = (await db.execute(
        select(StockBalance).where(StockBalance.product_id == product_id)
    )).scalars().all()

    total_physical = Decimal("0.0000")
    total_saleable = Decimal("0.0000")
    total_quarantined_damaged = Decimal("0.0000")
    total_expired = Decimal("0.0000")

    batch_views: List[BatchAvailabilityOut] = []

    for bal in balances:
        batch = (await db.execute(select(Batch).where(Batch.id == bal.batch_id))).scalar_one_or_none()
        if not batch:
            continue

        # Get latest approved price
        price = (await db.execute(
            select(PriceVersion).where(
                PriceVersion.batch_id == batch.id,
                PriceVersion.status == "APPROVED"
            ).order_by(PriceVersion.version_number.desc())
        )).scalar_one_or_none()

        is_expired = False
        days_to_expiry = None
        if batch.expiry_date:
            days_to_expiry = (batch.expiry_date - today).days
            if batch.expiry_date < today:
                is_expired = True

        total_physical += bal.quantity

        is_condition_blocked = bal.condition in ("QUARANTINED", "DAMAGED")
        if is_condition_blocked:
            total_quarantined_damaged += bal.quantity
            saleable_qty = Decimal("0.0000")
        elif is_expired:
            total_expired += bal.quantity
            saleable_qty = Decimal("0.0000")
        else:
            saleable_qty = bal.quantity
            total_saleable += bal.quantity

        batch_views.append(
            BatchAvailabilityOut(
                batch_id=batch.id,
                batch_code=batch.batch_code,
                expiry_date=batch.expiry_date,
                days_to_expiry=days_to_expiry,
                condition=bal.condition,
                physical_on_hand=bal.quantity,
                is_expired=is_expired,
                saleable_available=saleable_qty,
                approved_selling_price=price.selling_price if price else None
            )
        )

    # Sort batches by FEFO (earliest expiry first)
    batch_views.sort(key=lambda x: (x.expiry_date or date.max))

    return ProductAvailabilityOut(
        product_id=product.id,
        product_name=product.name,
        sku=product.sku,
        total_physical_on_hand=total_physical,
        total_saleable_available=total_saleable,
        total_quarantined_or_damaged=total_quarantined_damaged,
        total_expired=total_expired,
        batches=batch_views
    )

async def get_expiry_alerts(
    db: AsyncSession,
    window_days: int = 90
) -> List[ExpiryAlertOut]:
    """
    Returns soon-to-expire batches with physical stock remaining.
    """
    today = local_today()
    stmt = (
        select(Batch, Product, StockBalance)
        .join(Product, Product.id == Batch.product_id)
        .join(StockBalance, StockBalance.batch_id == Batch.id)
        .where(
            Batch.expiry_date != None,
            StockBalance.quantity > Decimal("0.0000")
        )
    )
    results = (await db.execute(stmt)).all()

    alerts: List[ExpiryAlertOut] = []
    for batch, prod, bal in results:
        days_remaining = (batch.expiry_date - today).days
        if days_remaining <= window_days:
            if days_remaining <= 30:
                tier = "CRITICAL"
            elif days_remaining <= 60:
                tier = "WARNING"
            else:
                tier = "NOTICE"

            alerts.append(
                ExpiryAlertOut(
                    batch_id=batch.id,
                    batch_code=batch.batch_code,
                    product_name=prod.name,
                    sku=prod.sku,
                    expiry_date=batch.expiry_date,
                    days_remaining=days_remaining,
                    quantity_on_hand=bal.quantity,
                    alert_tier=tier
                )
            )

    alerts.sort(key=lambda x: x.days_remaining)
    return alerts
