from app.services.numbering import next_document_number
from app.core.clock import local_today
import uuid
from decimal import Decimal
from typing import List, Optional
from datetime import date
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_, func
from fastapi import HTTPException, status

from app.models.batch import Batch, PriceVersion, BarcodeMap
from app.models.product import Product
from app.models.audit import AuditHistory
from app.schemas.batch import (
    BatchCreate, PriceVersionCreate,
    BarcodeCreateRequest, BarcodeResolveRequest, BarcodeResolveResponse,
    ResolutionStatus, BatchCandidate
)

async def _generate_batch_code(db: AsyncSession, product_sku: str) -> str:
    """Auto-generate batch code like BATCH-CARD80G-2026-001"""
    year = local_today().year
    return await next_document_number(db, Batch.batch_code, f"BATCH-{product_sku}-{year}-", width=3)

async def create_batch(
    db: AsyncSession,
    data: BatchCreate,
    user_id: uuid.UUID
) -> Batch:
    # Verify product exists
    product = (await db.execute(select(Product).where(Product.id == data.product_id))).scalar_one_or_none()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found.")

    batch_code = await _generate_batch_code(db, product.sku)

    batch = Batch(
        batch_code=batch_code,
        product_id=data.product_id,
        supplier_id=data.supplier_id,
        purchase_order_id=data.purchase_order_id,
        manufacture_date=data.manufacture_date,
        expiry_date=data.expiry_date,
        supplier_batch_ref=data.supplier_batch_ref,
        received_quantity=Decimal("0.0000"),
        status="DRAFT",
        notes=data.notes,
        created_by=user_id
    )
    db.add(batch)
    await db.flush()

    db.add(AuditHistory(
        actor_id=user_id,
        action="CREATE",
        entity_type="BATCH",
        entity_id=batch.id,
        after_state={"batch_code": batch_code, "product_sku": product.sku}
    ))
    await db.commit()
    await db.refresh(batch)
    return batch

async def create_price_version(
    db: AsyncSession,
    data: PriceVersionCreate,
    user_id: uuid.UUID
) -> PriceVersion:
    # Verify batch exists
    batch = (await db.execute(select(Batch).where(Batch.id == data.batch_id))).scalar_one_or_none()
    if not batch:
        raise HTTPException(status_code=404, detail="Batch not found.")

    # Get next version number for this batch
    latest_version = (await db.execute(
        select(func.max(PriceVersion.version_number)).where(PriceVersion.batch_id == data.batch_id)
    )).scalar() or 0

    # Supersede any currently active/approved price for this batch
    active_prices_stmt = select(PriceVersion).where(
        PriceVersion.batch_id == data.batch_id,
        PriceVersion.status == "APPROVED"
    )
    active_prices = (await db.execute(active_prices_stmt)).scalars().all()
    for ap in active_prices:
        ap.status = "SUPERSEDED"

    price = PriceVersion(
        batch_id=data.batch_id,
        version_number=latest_version + 1,
        purchase_cost=data.purchase_cost,
        mrp=data.mrp,
        selling_price=data.selling_price,
        tax_rate_percent=data.tax_rate_percent,
        tax_inclusive=data.tax_inclusive,
        status="DRAFT",
        effective_from=data.effective_from
    )
    db.add(price)
    await db.flush()

    db.add(AuditHistory(
        actor_id=user_id,
        action="CREATE",
        entity_type="PRICE_VERSION",
        entity_id=price.id,
        after_state={
            "batch_id": str(data.batch_id),
            "version": price.version_number,
            "selling_price": str(data.selling_price)
        }
    ))
    await db.commit()
    await db.refresh(price)
    return price

async def approve_price_version(
    db: AsyncSession,
    price_id: uuid.UUID,
    approver_id: uuid.UUID
) -> PriceVersion:
    price = (await db.execute(select(PriceVersion).where(PriceVersion.id == price_id))).scalar_one_or_none()
    if not price:
        raise HTTPException(status_code=404, detail="Price version not found.")
    if price.status != "DRAFT":
        raise HTTPException(status_code=400, detail=f"Only DRAFT prices can be approved. Current: {price.status}")

    price.status = "APPROVED"
    price.approved_by = approver_id

    db.add(AuditHistory(
        actor_id=approver_id,
        action="APPROVE",
        entity_type="PRICE_VERSION",
        entity_id=price.id,
        after_state={"status": "APPROVED", "version": price.version_number}
    ))
    await db.commit()
    await db.refresh(price)
    return price

# ─── Barcode Service (Module 08) ─────────────────────────────────────────────

async def register_barcode(
    db: AsyncSession,
    data: BarcodeCreateRequest,
    user_id: uuid.UUID
) -> BarcodeMap:
    """
    Register a barcode string in the system.
    IMPORTANT: Barcode is ALWAYS a string — preserves leading zeros.
    """
    # Check for duplicate active barcode with same linkage
    existing = (await db.execute(
        select(BarcodeMap).where(
            BarcodeMap.barcode == data.barcode,
            BarcodeMap.is_active == True
        )
    )).scalar_one_or_none()
    if existing:
        raise HTTPException(
            status_code=409,
            detail=f"Active barcode '{data.barcode}' already registered. Deactivate it before reassigning."
        )

    barcode = BarcodeMap(
        barcode=data.barcode,  # Stored as-is, string, no int conversion!
        product_id=data.product_id,
        batch_id=data.batch_id,
        barcode_type=data.barcode_type,
        is_active=True,
        created_by=user_id
    )
    db.add(barcode)
    await db.commit()
    await db.refresh(barcode)
    return barcode

async def resolve_barcode(
    db: AsyncSession,
    payload: BarcodeResolveRequest
) -> BarcodeResolveResponse:
    """
    MODULE 08 — Barcode Resolution Engine.

    Given a scanned barcode string, determine what product/batch it maps to.
    Returns one of 4 resolution statuses:
    - RESOLVED: exactly one batch matched
    - BATCH_SELECTION_REQUIRED: product found but multiple batches
    - CONFLICT: same barcode maps to different products (data error)
    - UNKNOWN: barcode not in system
    """
    code = payload.code  # Keep as-is — do NOT convert to int

    # 1. Find all active mappings for this barcode
    mappings = (await db.execute(
        select(BarcodeMap).where(
            BarcodeMap.barcode == code,
            BarcodeMap.is_active == True
        )
    )).scalars().all()

    if not mappings:
        return BarcodeResolveResponse(
            code=code,
            resolution_status=ResolutionStatus.UNKNOWN,
            message=f"Barcode '{code}' is not registered in the system."
        )

    # 2. Check how many distinct products this barcode maps to
    product_ids = set(m.product_id for m in mappings if m.product_id)
    if len(product_ids) > 1:
        return BarcodeResolveResponse(
            code=code,
            resolution_status=ResolutionStatus.CONFLICT,
            message=f"Barcode '{code}' maps to {len(product_ids)} different products. Data conflict — please report to manager."
        )

    # 3. We have exactly one product
    product_id = list(product_ids)[0] if product_ids else None
    product = (await db.execute(select(Product).where(Product.id == product_id))).scalar_one_or_none()

    # 4. Check batch-specific mappings
    batch_ids = set(m.batch_id for m in mappings if m.batch_id)

    if len(batch_ids) == 1:
        # Perfect — single batch resolved
        batch_id = list(batch_ids)[0]
        batch = (await db.execute(select(Batch).where(Batch.id == batch_id))).scalar_one_or_none()
        return BarcodeResolveResponse(
            code=code,
            resolution_status=ResolutionStatus.RESOLVED,
            product_id=product_id,
            product_name=product.name if product else None,
            product_sku=product.sku if product else None,
            resolved_batch_id=batch_id,
            resolved_batch_code=batch.batch_code if batch else None,
            message="Barcode resolved successfully."
        )

    # 5. No specific batch — look up all ACTIVE/APPROVED batches for this product
    today = local_today()
    batches_stmt = select(Batch).where(
        Batch.product_id == product_id,
        Batch.status.in_(["ACTIVE", "APPROVED"])
    )
    # For BILLING context: exclude expired batches
    if payload.operation_context == "BILLING":
        batches_stmt = batches_stmt.where(
            (Batch.expiry_date == None) | (Batch.expiry_date >= today)
        )
    all_batches = (await db.execute(batches_stmt)).scalars().all()

    if len(all_batches) == 1:
        b = all_batches[0]
        return BarcodeResolveResponse(
            code=code,
            resolution_status=ResolutionStatus.RESOLVED,
            product_id=product_id,
            product_name=product.name if product else None,
            product_sku=product.sku if product else None,
            resolved_batch_id=b.id,
            resolved_batch_code=b.batch_code,
            message="Barcode resolved to single available batch."
        )

    # 6. Multiple batches — user must choose
    candidates = [
        BatchCandidate(
            batch_id=b.id,
            batch_code=b.batch_code,
            expiry_date=b.expiry_date,
            received_quantity=b.received_quantity,
            status=b.status
        )
        for b in all_batches
    ]
    return BarcodeResolveResponse(
        code=code,
        resolution_status=ResolutionStatus.BATCH_SELECTION_REQUIRED,
        product_id=product_id,
        product_name=product.name if product else None,
        product_sku=product.sku if product else None,
        batch_candidates=candidates,
        message=f"Product identified but {len(candidates)} batches available. Please select the correct batch."
    )
