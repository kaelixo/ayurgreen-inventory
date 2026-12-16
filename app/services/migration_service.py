from app.services.numbering import next_document_number
from app.core.clock import local_today
import uuid
import hashlib
import json
from decimal import Decimal
from typing import List, Optional
from datetime import datetime, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from fastapi import HTTPException, status

from app.models.migration import MigrationImportJob, MigrationStagingRow
from app.models.product import Product
from app.models.batch import Batch, PriceVersion
from app.models.audit import AuditHistory
from app.schemas.migration import (
    MigrationJobCreate,
    MapRowRequest,
    DryRunResponse,
    PublishOpeningStockRequest
)
from app.services.ledger_service import post_stock_movement

def compute_payload_hash(source_file_name: str, rows_data: list) -> str:
    content = source_file_name + json.dumps(rows_data, sort_keys=True, default=str)
    return hashlib.sha256(content.encode("utf-8")).hexdigest()

async def create_migration_job(
    db: AsyncSession,
    data: MigrationJobCreate,
    user_id: uuid.UUID
) -> MigrationImportJob:
    # 1. Compute deterministic hash of source payload
    rows_dict = [r.model_dump() for r in data.rows]
    file_hash = compute_payload_hash(data.source_file_name, rows_dict)

    # 2. Prevent duplicate file re-upload (Module 16 acceptance criteria)
    existing_job = (await db.execute(
        select(MigrationImportJob).where(MigrationImportJob.file_hash == file_hash)
    )).scalar_one_or_none()
    if existing_job:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"This exact file/data export has already been imported under Job '{existing_job.job_number}'. Re-uploading is blocked to prevent duplicate opening balances."
        )

    # 3. Generate sequential Job Number
    from datetime import date
    year = local_today().year
    job_number = await next_document_number(db, MigrationImportJob.job_number, f"MIG-{year}-")

    job = MigrationImportJob(
        job_number=job_number,
        source_file_name=data.source_file_name,
        file_hash=file_hash,
        total_rows=len(data.rows),
        status="UPLOADED",
        uploaded_by=user_id
    )
    db.add(job)
    await db.flush()

    # 4. Insert staging rows
    valid_count = 0
    invalid_count = 0

    for idx, r in enumerate(data.rows):
        val_status = "UNMAPPED_PRODUCT"
        val_err = "No canonical product linked"
        val_qty = r.legacy_quantity
        val_cost = r.legacy_unit_cost or Decimal("0.00")

        # Check if caller already supplied a canonical product ID
        if r.canonical_product_id:
            prod = (await db.execute(
                select(Product).where(Product.id == r.canonical_product_id, Product.is_active == True)
            )).scalar_one_or_none()
            if prod:
                val_status = "VALID"
                val_err = None
                valid_count += 1
            else:
                val_status = "UNMAPPED_PRODUCT"
                val_err = "Assigned product is inactive or not found"
                invalid_count += 1
        else:
            invalid_count += 1

        staging_row = MigrationStagingRow(
            job_id=job.id,
            row_index=idx + 1,
            legacy_item_id=r.legacy_item_id,
            legacy_item_name=r.legacy_item_name,
            legacy_category=r.legacy_category,
            legacy_pack_size=r.legacy_pack_size,
            legacy_barcode=r.legacy_barcode,
            legacy_batch_code=r.legacy_batch_code,
            legacy_quantity=r.legacy_quantity,
            legacy_unit_cost=r.legacy_unit_cost,
            canonical_product_id=r.canonical_product_id,
            validated_quantity=val_qty,
            validated_unit_cost=val_cost,
            validation_status=val_status,
            validation_errors=val_err
        )
        db.add(staging_row)

    job.valid_rows = valid_count
    job.invalid_rows = invalid_count
    job.status = "PROFILED"

    await db.commit()
    await db.refresh(job)
    return job

async def map_staging_row(
    db: AsyncSession,
    job_id: uuid.UUID,
    row_id: uuid.UUID,
    data: MapRowRequest
) -> MigrationStagingRow:
    row = (await db.execute(
        select(MigrationStagingRow).where(MigrationStagingRow.id == row_id, MigrationStagingRow.job_id == job_id)
    )).scalar_one_or_none()
    if not row:
        raise HTTPException(status_code=404, detail="Staging row not found.")

    job = (await db.execute(select(MigrationImportJob).where(MigrationImportJob.id == job_id))).scalar_one_or_none()
    if job.status == "PUBLISHED":
        raise HTTPException(status_code=400, detail="Cannot modify rows of an already published migration job.")

    # Validate target canonical product
    prod = (await db.execute(
        select(Product).where(Product.id == data.canonical_product_id, Product.is_active == True)
    )).scalar_one_or_none()
    if not prod:
        raise HTTPException(status_code=404, detail="Target canonical product is inactive or not found.")

    row.canonical_product_id = prod.id
    if data.canonical_batch_id:
        row.canonical_batch_id = data.canonical_batch_id
    if data.validated_quantity is not None:
        row.validated_quantity = data.validated_quantity
    if data.validated_unit_cost is not None:
        row.validated_unit_cost = data.validated_unit_cost

    row.validation_status = "VALID"
    row.validation_errors = None

    await db.commit()
    await db.refresh(row)
    return row

async def execute_dry_run(
    db: AsyncSession,
    job_id: uuid.UUID
) -> DryRunResponse:
    job = (await db.execute(select(MigrationImportJob).where(MigrationImportJob.id == job_id))).scalar_one_or_none()
    if not job:
        raise HTTPException(status_code=404, detail="Migration job not found.")
    if job.status == "PUBLISHED":
        raise HTTPException(status_code=400, detail="This migration job has already been published.")

    valid_rows = [r for r in job.rows if r.validation_status == "VALID"]
    invalid_rows = [r for r in job.rows if r.validation_status != "VALID"]

    total_qty = sum(r.validated_quantity for r in valid_rows)
    total_val = sum(r.validated_quantity * r.validated_unit_cost for r in valid_rows)

    blockers = []
    if invalid_rows:
        blockers.append(f"{len(invalid_rows)} row(s) remain unmapped or have unresolved validation errors.")
    
    can_publish = len(blockers) == 0 and len(valid_rows) > 0

    job.valid_rows = len(valid_rows)
    job.invalid_rows = len(invalid_rows)
    job.dry_run_summary = {
        "valid_rows": len(valid_rows),
        "invalid_rows": len(invalid_rows),
        "total_opening_quantity": str(total_qty),
        "total_opening_valuation": str(total_val),
        "can_publish": can_publish,
        "blockers": blockers
    }
    if can_publish:
        job.status = "DRY_RUN_PASSED"

    await db.commit()
    await db.refresh(job)

    return DryRunResponse(
        job_id=job.id,
        total_rows=job.total_rows,
        valid_rows=len(valid_rows),
        invalid_rows=len(invalid_rows),
        total_opening_quantity=total_qty,
        total_opening_valuation=total_val,
        can_publish=can_publish,
        blockers=blockers
    )

async def publish_opening_stock(
    db: AsyncSession,
    job_id: uuid.UUID,
    payload: PublishOpeningStockRequest,
    user_id: uuid.UUID
) -> MigrationImportJob:
    """
    Publish opening stock into the ledger.
    Rules:
    - DRY_RUN_PASSED required.
    - Publication happens EXACTLY ONCE.
    - Every row writes an immutable OPENING_BALANCE movement.
    """
    job = (await db.execute(select(MigrationImportJob).where(MigrationImportJob.id == job_id))).scalar_one_or_none()
    if not job:
        raise HTTPException(status_code=404, detail="Migration job not found.")
    
    if job.status == "PUBLISHED":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Job '{job.job_number}' was already published under Publication ID '{job.publication_id}' at {job.published_at}. Duplicate publication is strictly prohibited."
        )

    if job.status != "DRY_RUN_PASSED":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot publish opening stock: a clean dry run without blockers must pass first."
        )

    # Check publication ID uniqueness
    pub_exists = (await db.execute(
        select(MigrationImportJob).where(MigrationImportJob.publication_id == payload.publication_id)
    )).scalar_one_or_none()
    if pub_exists:
        raise HTTPException(
            status_code=409,
            detail=f"Publication ID '{payload.publication_id}' has already been used."
        )

    # Publish each valid row
    for row in job.rows:
        if row.validation_status != "VALID" or not row.canonical_product_id:
            continue

        prod = (await db.execute(select(Product).where(Product.id == row.canonical_product_id))).scalar_one_or_none()
        
        # 1. Find or create an opening batch for this product
        batch = None
        if row.canonical_batch_id:
            batch = (await db.execute(select(Batch).where(Batch.id == row.canonical_batch_id))).scalar_one_or_none()
        
        if not batch:
            batch_code = f"BATCH-OPENING-{prod.sku}"
            batch = (await db.execute(select(Batch).where(Batch.batch_code == batch_code))).scalar_one_or_none()
            if not batch:
                batch = Batch(
                    batch_code=batch_code,
                    product_id=prod.id,
                    status="ACTIVE",
                    notes="Created via opening stock publication",
                    created_by=user_id
                )
                db.add(batch)
                await db.flush()

                # Add an approved opening price version
                opening_cost = row.validated_unit_cost or Decimal("30.00")
                pver = PriceVersion(
                    batch_id=batch.id,
                    version_number=1,
                    purchase_cost=opening_cost,
                    mrp=opening_cost * Decimal("1.5"),
                    selling_price=opening_cost * Decimal("1.4"),
                    tax_rate_percent=Decimal("5.00"),
                    status="APPROVED",
                    approved_by=user_id
                )
                db.add(pver)
                await db.flush()

        row.canonical_batch_id = batch.id

        # 2. Post immutable StockMovement through the Ledger Engine
        idempotency_key = f"MIG-{job.id}-ROW-{row.id}"
        await post_stock_movement(
            db,
            idempotency_key=idempotency_key,
            document_type="OPENING_BALANCE",
            source_id=job.id,
            source_line_id=row.id,
            product_id=prod.id,
            batch_id=batch.id,
            condition="AVAILABLE",
            location="MAIN_STORE",
            quantity_delta=row.validated_quantity, # Positive addition
            unit_cost=row.validated_unit_cost,
            user_id=user_id
        )

    job.status = "PUBLISHED"
    job.approved_by = user_id
    job.approved_at = datetime.now(timezone.utc)
    job.publication_id = payload.publication_id
    job.published_at = datetime.now(timezone.utc)
    job.reconciliation_notes = payload.reconciliation_notes

    db.add(AuditHistory(
        actor_id=user_id,
        action="PUBLISH_OPENING_STOCK",
        entity_type="MIGRATION",
        entity_id=job.id,
        after_state={"publication_id": job.publication_id, "valid_rows": job.valid_rows}
    ))

    await db.commit()
    await db.refresh(job)
    return job
