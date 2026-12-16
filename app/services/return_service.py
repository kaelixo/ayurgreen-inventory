from app.services.numbering import next_document_number
from app.core.clock import local_today
import uuid
from decimal import Decimal
from typing import List, Optional
from datetime import datetime, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from fastapi import HTTPException, status

from app.models.stock_control import StockReturnLoss, StockReturnLossLine
from app.models.product import Product
from app.models.batch import Batch
from app.models.audit import AuditHistory
from app.schemas.stock_control import StockReturnLossCreate
from app.services.ledger_service import post_stock_movement

async def create_return_loss_draft(
    db: AsyncSession,
    data: StockReturnLossCreate,
    user_id: uuid.UUID
) -> StockReturnLoss:
    from datetime import date
    year = local_today().year
    prefix_map = {
        "CUSTOMER_RETURN": "CRET",
        "SUPPLIER_RETURN": "SRET",
        "WRITE_OFF": "WOFF",
        "CONDITION_TRANSFER": "COND"
    }
    prefix = prefix_map.get(data.doc_type, "RET")
    doc_number = await next_document_number(db, StockReturnLoss.document_number, f"{prefix}-{year}-")

    header = StockReturnLoss(
        document_number=doc_number,
        doc_type=data.doc_type,
        source_reference=data.source_reference,
        reason=data.reason,
        status="DRAFT",
        created_by=user_id
    )
    db.add(header)
    await db.flush()

    for line in data.lines:
        # If CONDITION_TRANSFER, to_condition must be provided and different from from_condition
        if data.doc_type == "CONDITION_TRANSFER":
            if not line.to_condition or line.to_condition == line.from_condition:
                raise HTTPException(
                    status_code=400,
                    detail="Condition transfer requires a distinct 'to_condition'."
                )
        db_line = StockReturnLossLine(
            header_id=header.id,
            product_id=line.product_id,
            batch_id=line.batch_id,
            quantity=line.quantity,
            from_condition=line.from_condition,
            to_condition=line.to_condition,
            location=line.location,
            inspection_notes=line.inspection_notes
        )
        db.add(db_line)

    await db.commit()
    await db.refresh(header)
    return header

async def post_return_loss(
    db: AsyncSession,
    document_id: uuid.UUID,
    user_id: uuid.UUID
) -> StockReturnLoss:
    header = (await db.execute(
        select(StockReturnLoss).where(StockReturnLoss.id == document_id)
    )).scalar_one_or_none()
    if not header:
        raise HTTPException(status_code=404, detail="Return/Loss document not found.")
    if header.status != "DRAFT":
        raise HTTPException(status_code=400, detail=f"Cannot post document in state '{header.status}'.")

    for line in header.lines:
        if header.doc_type == "CUSTOMER_RETURN":
            # Physically accepted units add to stock (+)
            target_condition = line.to_condition or line.from_condition or "AVAILABLE"
            await post_stock_movement(
                db,
                idempotency_key=f"CRET-{header.id}-LINE-{line.id}",
                document_type="CUSTOMER_RETURN",
                source_id=header.id,
                source_line_id=line.id,
                product_id=line.product_id,
                batch_id=line.batch_id,
                condition=target_condition,
                location=line.location,
                quantity_delta=line.quantity, # Positive addition
                unit_cost=None,
                user_id=user_id
            )

        elif header.doc_type == "SUPPLIER_RETURN":
            # Approved return dispatch deducts stock (-)
            await post_stock_movement(
                db,
                idempotency_key=f"SRET-{header.id}-LINE-{line.id}",
                document_type="SUPPLIER_RETURN",
                source_id=header.id,
                source_line_id=line.id,
                product_id=line.product_id,
                batch_id=line.batch_id,
                condition=line.from_condition,
                location=line.location,
                quantity_delta=-line.quantity, # Negative deduction
                unit_cost=None,
                user_id=user_id
            )

        elif header.doc_type == "WRITE_OFF":
            # Write-off / damage deduction (-)
            await post_stock_movement(
                db,
                idempotency_key=f"WOFF-{header.id}-LINE-{line.id}",
                document_type="WRITE_OFF",
                source_id=header.id,
                source_line_id=line.id,
                product_id=line.product_id,
                batch_id=line.batch_id,
                condition=line.from_condition,
                location=line.location,
                quantity_delta=-line.quantity, # Negative deduction
                unit_cost=None,
                user_id=user_id
            )

        elif header.doc_type == "CONDITION_TRANSFER":
            # Paired bucket transfer (Net change = 0)
            # Step A: Deduct from source condition
            await post_stock_movement(
                db,
                idempotency_key=f"COND-OUT-{header.id}-LINE-{line.id}",
                document_type="CONDITION_TRANSFER_OUT",
                source_id=header.id,
                source_line_id=line.id,
                product_id=line.product_id,
                batch_id=line.batch_id,
                condition=line.from_condition,
                location=line.location,
                quantity_delta=-line.quantity,
                unit_cost=None,
                user_id=user_id
            )
            # Step B: Add to target condition
            await post_stock_movement(
                db,
                idempotency_key=f"COND-IN-{header.id}-LINE-{line.id}",
                document_type="CONDITION_TRANSFER_IN",
                source_id=header.id,
                source_line_id=line.id,
                product_id=line.product_id,
                batch_id=line.batch_id,
                condition=line.to_condition,
                location=line.location,
                quantity_delta=line.quantity,
                unit_cost=None,
                user_id=user_id
            )

    header.status = "POSTED"
    header.approved_by = user_id
    header.posted_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(header)
    return header
