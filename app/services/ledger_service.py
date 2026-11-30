import uuid
import json
from decimal import Decimal
from typing import Optional
from datetime import datetime, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from fastapi import HTTPException, status

from app.models.ledger import StockBalance, StockMovement, OutboxEvent


async def post_stock_movement(
    db: AsyncSession,
    *,
    idempotency_key: str,
    document_type: str,
    source_id: uuid.UUID,
    source_line_id: uuid.UUID,
    product_id: uuid.UUID,
    batch_id: uuid.UUID,
    condition: str,
    location: str,
    quantity_delta: Decimal,
    unit_cost: Optional[Decimal],
    user_id: uuid.UUID,
) -> StockMovement:
    """
    THE CORE POSTING ENGINE — Module 09

    This function is called every time stock changes (in or out).
    It is designed to be:
    - ATOMIC: everything succeeds or nothing does
    - IDEMPOTENT: same request twice = safe, returns original
    - DEADLOCK-SAFE: rows are locked in a consistent order

    How it works:
    1. Check idempotency key — if already posted, return original
    2. Lock the StockBalance row with FOR UPDATE (prevents two
       simultaneous requests from reading the same balance)
    3. Guard against negative stock (can't sell what isn't there)
    4. Update the balance
    5. Write an immutable StockMovement record

    IMPORTANT: This must always be called INSIDE an open transaction.
    The caller is responsible for commit/rollback.
    """

    # ── STEP 1: Idempotency Check ──────────────────────────────────────────
    # If the same idempotency key was already posted, return the original
    # movement safely. This handles network retries and double-clicks.
    existing_move = (await db.execute(
        select(StockMovement).where(StockMovement.idempotency_key == idempotency_key)
    )).scalar_one_or_none()

    if existing_move:
        return existing_move  # Already posted, return safely

    # ── STEP 2: Lock the balance row ──────────────────────────────────────
    # with_for_update() = "SELECT ... FOR UPDATE" in SQL
    # This locks the row so no other request can read OR write it
    # until our transaction completes. Prevents race conditions.
    balance_stmt = (
        select(StockBalance)
        .where(
            StockBalance.product_id == product_id,
            StockBalance.batch_id == batch_id,
            StockBalance.condition == condition,
            StockBalance.location == location,
        )
        .with_for_update()
    )
    balance = (await db.execute(balance_stmt)).scalar_one_or_none()

    # ── STEP 3: Create balance row if it doesn't exist yet ────────────────
    if not balance:
        if quantity_delta < Decimal("0.0000"):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Insufficient stock: no balance record exists for this product/batch/location."
            )
        balance = StockBalance(
            product_id=product_id,
            batch_id=batch_id,
            condition=condition,
            location=location,
            quantity=Decimal("0.0000"),
            version=1
        )
        db.add(balance)
        await db.flush()  # Get the ID without committing

    # ── STEP 4: Guard against negative stock ──────────────────────────────
    # quantity_delta is negative for stock-out operations
    new_quantity = balance.quantity + quantity_delta
    if new_quantity < Decimal("0.0000"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Insufficient stock: attempted to deduct {abs(quantity_delta)}, "
                f"but only {balance.quantity} available "
                f"[product={product_id}, batch={batch_id}, condition={condition}]"
            )
        )

    # ── STEP 5: Update balance ─────────────────────────────────────────────
    balance.quantity = new_quantity
    balance.version += 1  # Increment version for optimistic lock tracking

    # ── STEP 6: Write immutable ledger entry ──────────────────────────────
    movement = StockMovement(
        document_type=document_type,
        source_id=source_id,
        source_line_id=source_line_id,
        idempotency_key=idempotency_key,
        product_id=product_id,
        batch_id=batch_id,
        condition=condition,
        location=location,
        quantity=quantity_delta,       # Positive = IN, Negative = OUT
        unit_cost_snapshot=unit_cost,
        posted_by_user_id=user_id,
        posted_at=datetime.now(timezone.utc)
    )
    db.add(movement)
    await db.flush()

    return movement


async def enqueue_outbox_event(
    db: AsyncSession,
    *,
    event_type: str,
    payload: dict,
) -> OutboxEvent:
    """
    Write an outbox event INSIDE the same transaction as the GRN posting.

    This guarantees: if the GRN posts successfully, the outbox event
    is also recorded. A background worker will process it later.

    Use this for:
    - PRINT_LABELS: tell the local counter printer to print labels
    - SYNC_BILLING: sync stock data to billing system
    """
    event = OutboxEvent(
        event_type=event_type,
        payload=json.dumps(payload),
        status="PENDING",
        attempts=0
    )
    db.add(event)
    await db.flush()
    return event


async def get_stock_balance(
    db: AsyncSession,
    product_id: uuid.UUID,
    batch_id: Optional[uuid.UUID] = None
) -> list:
    """
    Get current stock balances for a product (optionally filtered by batch).
    Returns the CURRENT state from the balance table (pre-computed totals).
    """
    stmt = select(StockBalance).where(StockBalance.product_id == product_id)
    if batch_id:
        stmt = stmt.where(StockBalance.batch_id == batch_id)
    result = await db.execute(stmt)
    return list(result.scalars().all())
