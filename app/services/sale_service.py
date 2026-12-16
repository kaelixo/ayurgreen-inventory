from app.services.numbering import next_document_number
from app.core.clock import local_today
import uuid
from decimal import Decimal
from typing import Optional, List
from datetime import datetime, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from fastapi import HTTPException, status

from app.models.stock_control import SaleEvent, ManualStockIssue
from app.models.product import Product
from app.models.batch import Batch
from app.models.audit import AuditHistory
from app.schemas.stock_control import SaleEventCreate, ManualIssueCreate
from app.services.ledger_service import post_stock_movement

async def process_sale_event(
    db: AsyncSession,
    data: SaleEventCreate,
    user_id: uuid.UUID,
    *,
    commit: bool = True,
) -> SaleEvent:
    """
    MODULE 12 — Process Sale Event
    Rules:
    - If unpaid: save as PENDING without stock movement.
    - If paid: post stock deduction (-quantity) once using deterministic idempotency key.
    - Retries with the same bill_id + revision + line_id do not duplicate deductions.
    """
    idempotency_key = f"SALE-{data.external_bill_id}-REV-{data.revision}-LINE-{data.line_id}"

    # 1. Check existing sale event
    existing = (await db.execute(
        select(SaleEvent).where(SaleEvent.idempotency_key == idempotency_key)
    )).scalar_one_or_none()

    if existing:
        # If it was previously unpaid and now is paid -> trigger deduction
        if not existing.is_paid and data.is_paid:
            existing.is_paid = True
            existing.paid_at = data.paid_at or datetime.now(timezone.utc)
            # Post deduction
            await post_stock_movement(
                db,
                idempotency_key=f"POST-{idempotency_key}",
                document_type="SALE",
                source_id=existing.id,
                source_line_id=existing.id,
                product_id=existing.product_id,
                batch_id=existing.batch_id,
                condition="AVAILABLE",
                location="MAIN_STORE",
                quantity_delta=-existing.quantity, # Negative deduction
                unit_cost=None,
                user_id=user_id
            )
            existing.status = "POSTED"
            if commit:
                await db.commit()
                await db.refresh(existing)
        return existing

    # 2. Verify product and batch
    prod = (await db.execute(select(Product).where(Product.id == data.product_id))).scalar_one_or_none()
    batch = (await db.execute(select(Batch).where(Batch.id == data.batch_id))).scalar_one_or_none()
    if not prod or not batch:
        raise HTTPException(status_code=404, detail="Product or Batch not found for sale event.")

    sale_ev = SaleEvent(
        external_bill_id=data.external_bill_id,
        revision=data.revision,
        line_id=data.line_id,
        idempotency_key=idempotency_key,
        product_id=data.product_id,
        batch_id=data.batch_id,
        quantity=data.quantity,
        price_snapshot=data.price_snapshot,
        is_paid=data.is_paid,
        paid_at=data.paid_at or (datetime.now(timezone.utc) if data.is_paid else None),
        status="PENDING"
    )
    db.add(sale_ev)
    await db.flush()

    # 3. If paid upon receipt, post stock deduction immediately
    if data.is_paid:
        await post_stock_movement(
            db,
            idempotency_key=f"POST-{idempotency_key}",
            document_type="SALE",
            source_id=sale_ev.id,
            source_line_id=sale_ev.id,
            product_id=sale_ev.product_id,
            batch_id=sale_ev.batch_id,
            condition="AVAILABLE",
            location="MAIN_STORE",
            quantity_delta=-sale_ev.quantity, # Negative deduction
            unit_cost=None,
            user_id=user_id
        )
        sale_ev.status = "POSTED"

    if commit:
        await db.commit()
        await db.refresh(sale_ev)
    return sale_ev

async def create_manual_issue(
    db: AsyncSession,
    data: ManualIssueCreate,
    user_id: uuid.UUID
) -> ManualStockIssue:
    from datetime import date
    year = local_today().year
    issue_number = await next_document_number(db, ManualStockIssue.issue_number, f"ISS-{year}-")

    issue = ManualStockIssue(
        issue_number=issue_number,
        reason=data.reason,
        product_id=data.product_id,
        batch_id=data.batch_id,
        quantity=data.quantity,
        location=data.location,
        status="DRAFT",
        requester_id=user_id
    )
    db.add(issue)
    await db.commit()
    await db.refresh(issue)
    return issue

async def post_manual_issue(
    db: AsyncSession,
    issue_id: uuid.UUID,
    user_id: uuid.UUID
) -> ManualStockIssue:
    issue = (await db.execute(select(ManualStockIssue).where(ManualStockIssue.id == issue_id))).scalar_one_or_none()
    if not issue:
        raise HTTPException(status_code=404, detail="Manual stock issue not found.")
    if issue.status != "DRAFT":
        raise HTTPException(status_code=400, detail=f"Cannot post issue with status '{issue.status}'.")

    idempotency_key = f"MANUAL-ISSUE-{issue.id}"
    await post_stock_movement(
        db,
        idempotency_key=idempotency_key,
        document_type="MANUAL_ISSUE",
        source_id=issue.id,
        source_line_id=issue.id,
        product_id=issue.product_id,
        batch_id=issue.batch_id,
        condition="AVAILABLE",
        location=issue.location,
        quantity_delta=-issue.quantity,
        unit_cost=None,
        user_id=user_id
    )

    issue.status = "POSTED"
    issue.approver_id = user_id
    issue.posted_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(issue)
    return issue
