from app.services.numbering import next_document_number
from app.core.clock import local_today
import uuid
from decimal import Decimal
from typing import List, Optional
from datetime import datetime, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from fastapi import HTTPException, status

from app.models.stock_control import AuditSession, AuditSessionLine
from app.models.ledger import StockBalance
from app.schemas.stock_control import AuditSessionCreate, AuditCountEntry
from app.services.ledger_service import post_stock_movement

async def create_audit_session(
    db: AsyncSession,
    data: AuditSessionCreate,
    user_id: uuid.UUID
) -> AuditSession:
    """
    MODULE 14 — Create Audit Session
    Captures snapshot of current ledger balances across the specified location.
    """
    from datetime import date
    year = local_today().year
    session_number = await next_document_number(db, AuditSession.session_number, f"AUD-{year}-")

    session = AuditSession(
        session_number=session_number,
        location=data.location,
        status="OPEN",
        snapshot_time=datetime.now(timezone.utc),
        assigned_counter_id=user_id
    )
    db.add(session)
    await db.flush()

    # Query existing balances in that location
    stmt = select(StockBalance).where(StockBalance.location == data.location)
    if data.product_ids:
        stmt = stmt.where(StockBalance.product_id.in_(data.product_ids))
    balances = (await db.execute(stmt)).scalars().all()

    for bal in balances:
        line = AuditSessionLine(
            session_id=session.id,
            product_id=bal.product_id,
            batch_id=bal.batch_id,
            condition=bal.condition,
            snapshot_quantity=bal.quantity,
            counted_quantity=None,
            variance=None,
            status="PENDING"
        )
        db.add(line)

    await db.commit()
    await db.refresh(session)
    return session

async def record_audit_counts(
    db: AsyncSession,
    session_id: uuid.UUID,
    counts: List[AuditCountEntry]
) -> AuditSession:
    session = (await db.execute(select(AuditSession).where(AuditSession.id == session_id))).scalar_one_or_none()
    if not session:
        raise HTTPException(status_code=404, detail="Audit session not found.")
    if session.status not in ("OPEN", "COUNTING"):
        raise HTTPException(status_code=400, detail=f"Cannot record counts for session in state '{session.status}'.")

    for c in counts:
        line = (await db.execute(
            select(AuditSessionLine).where(AuditSessionLine.id == c.line_id, AuditSessionLine.session_id == session.id)
        )).scalar_one_or_none()
        if line:
            line.counted_quantity = c.counted_quantity
            line.variance = c.counted_quantity - line.snapshot_quantity
            line.notes = c.notes
            line.status = "PENDING"

    session.status = "COUNTING"
    await db.commit()
    await db.refresh(session)
    return session

async def post_audit_adjustments(
    db: AsyncSession,
    session_id: uuid.UUID,
    user_id: uuid.UUID
) -> AuditSession:
    """
    Approve & post audit adjustment.
    Posts ONLY the delta variance (+ or -) through the ledger.
    """
    session = (await db.execute(select(AuditSession).where(AuditSession.id == session_id))).scalar_one_or_none()
    if not session:
        raise HTTPException(status_code=404, detail="Audit session not found.")
    if session.status != "COUNTING":
        raise HTTPException(status_code=400, detail=f"Audit session must be in 'COUNTING' state before posting.")

    for line in session.lines:
        if line.counted_quantity is None:
            raise HTTPException(
                status_code=400,
                detail=f"Line for product {line.product_id} has not been counted yet."
            )
        
        variance = line.variance or Decimal("0.0000")
        if variance != Decimal("0.0000"):
            # Post delta adjustment (+ or -)
            await post_stock_movement(
                db,
                idempotency_key=f"AUDIT-ADJ-{session.id}-LINE-{line.id}",
                document_type="AUDIT_ADJUSTMENT",
                source_id=session.id,
                source_line_id=line.id,
                product_id=line.product_id,
                batch_id=line.batch_id,
                condition=line.condition,
                location=session.location,
                quantity_delta=variance, # e.g. -2.0000 or +5.0000
                unit_cost=None,
                user_id=user_id
            )
        line.status = "APPROVED"

    session.status = "POSTED"
    session.approved_by = user_id
    session.posted_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(session)
    return session
