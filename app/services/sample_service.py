import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rbac import get_primary_role_code, get_role_display_name
from app.models.audit import AuditHistory
from app.models.auth import User
from app.models.ledger import StockBalance
from app.models.product import Product
from app.models.sample import StaffSampleIssue, StaffSampleQuota
from app.services.ledger_service import post_stock_movement

DEFAULT_SAMPLE_LIMIT = 5


async def get_staff_sample_quotas(db: AsyncSession) -> List[Dict[str, Any]]:
    users = (
        await db.execute(select(User).where(User.is_active == True).order_by(User.full_name))
    ).scalars().all()
    quotas = (await db.execute(select(StaffSampleQuota))).scalars().all()
    quota_by_user = {q.user_id: q.sample_limit for q in quotas}

    taken_rows = (
        await db.execute(
            select(StaffSampleIssue.staff_user_id, func.coalesce(func.sum(StaffSampleIssue.quantity), 0))
            .group_by(StaffSampleIssue.staff_user_id)
        )
    ).all()
    taken_by_user = {uid: int(float(total or 0)) for uid, total in taken_rows}

    result: List[Dict[str, Any]] = []
    for u in users:
        limit_val = quota_by_user.get(u.id, DEFAULT_SAMPLE_LIMIT)
        taken_val = taken_by_user.get(u.id, 0)
        remaining = max(0, limit_val - taken_val)
        role_code = get_primary_role_code(u)
        result.append({
            "user_id": str(u.id),
            "username": u.username,
            "full_name": u.full_name,
            "role_code": role_code,
            "role_label": get_role_display_name(role_code),
            "sample_limit": limit_val,
            "samples_taken": taken_val,
            "samples_remaining": remaining,
        })
    return result


async def update_staff_sample_limit(
    db: AsyncSession,
    staff_user_id: uuid.UUID,
    sample_limit: int,
    actor_id: uuid.UUID,
) -> Dict[str, Any]:
    if sample_limit < 0:
        raise HTTPException(status_code=400, detail="Sample limit cannot be negative.")
    target_user = (await db.execute(select(User).where(User.id == staff_user_id))).scalar_one_or_none()
    if not target_user:
        raise HTTPException(status_code=404, detail="Staff user not found.")

    quota = (
        await db.execute(select(StaffSampleQuota).where(StaffSampleQuota.user_id == staff_user_id))
    ).scalar_one_or_none()
    if quota:
        quota.sample_limit = int(sample_limit)
        quota.updated_by = actor_id
    else:
        quota = StaffSampleQuota(
            user_id=staff_user_id,
            sample_limit=int(sample_limit),
            updated_by=actor_id,
        )
        db.add(quota)

    db.add(
        AuditHistory(
            actor_id=actor_id,
            action="UPDATE_SAMPLE_QUOTA",
            entity_type="STAFF_SAMPLE_QUOTA",
            entity_id=staff_user_id,
            after_state={"username": target_user.username, "sample_limit": int(sample_limit)},
        )
    )
    await db.commit()

    taken_sum = (
        await db.execute(
            select(func.coalesce(func.sum(StaffSampleIssue.quantity), 0)).where(
                StaffSampleIssue.staff_user_id == staff_user_id
            )
        )
    ).scalar() or 0
    taken_val = int(float(taken_sum))
    return {
        "user_id": str(target_user.id),
        "username": target_user.username,
        "full_name": target_user.full_name,
        "sample_limit": int(sample_limit),
        "samples_taken": taken_val,
        "samples_remaining": max(0, int(sample_limit) - taken_val),
    }


async def list_sample_issues(db: AsyncSession, limit: int = 100) -> List[Dict[str, Any]]:
    rows = (
        await db.execute(
            select(StaffSampleIssue).order_by(StaffSampleIssue.created_at.desc()).limit(limit)
        )
    ).scalars().all()
    return [
        {
            "id": str(r.id),
            "bill_number": r.bill_number,
            "staff_user_id": str(r.staff_user_id),
            "staff_name": r.staff_name,
            "product_id": str(r.product_id),
            "sku": r.sku,
            "product_name": r.product_name,
            "batch_id": str(r.batch_id) if r.batch_id else None,
            "quantity": float(r.quantity),
            "source": r.source,
            "type_label": "Sample Product",
            "notes": r.notes or "",
            "created_at": r.created_at.isoformat() if r.created_at else "",
        }
        for r in rows
    ]


async def issue_staff_samples(
    db: AsyncSession,
    *,
    staff_user_id: uuid.UUID,
    items: List[Dict[str, Any]],
    source: str,
    notes: Optional[str],
    actor_id: uuid.UUID,
) -> Dict[str, Any]:
    if not items:
        raise HTTPException(status_code=400, detail="Add at least one sample product.")

    staff_user = (await db.execute(select(User).where(User.id == staff_user_id))).scalar_one_or_none()
    if not staff_user or not staff_user.is_active:
        raise HTTPException(status_code=404, detail="Selected staff member not found or inactive.")

    quota_row = (
        await db.execute(select(StaffSampleQuota).where(StaffSampleQuota.user_id == staff_user_id))
    ).scalar_one_or_none()
    sample_limit = quota_row.sample_limit if quota_row else DEFAULT_SAMPLE_LIMIT

    taken_sum = (
        await db.execute(
            select(func.coalesce(func.sum(StaffSampleIssue.quantity), 0)).where(
                StaffSampleIssue.staff_user_id == staff_user_id
            )
        )
    ).scalar() or 0
    already_taken = int(float(taken_sum))

    requested_total = 0
    normalized_items: List[Dict[str, Any]] = []
    for raw in items:
        qty = Decimal(str(raw.get("quantity") or 0))
        if qty <= 0:
            raise HTTPException(status_code=400, detail="Sample quantity must be greater than zero.")
        requested_total += int(qty)
        normalized_items.append({
            "sku": str(raw.get("sku") or "").strip().upper(),
            "product_id": raw.get("product_id"),
            "quantity": qty,
        })

    remaining = max(0, sample_limit - already_taken)
    if already_taken + requested_total > sample_limit:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Sample limit exceeded for {staff_user.full_name}: taken {already_taken} / limit {sample_limit} (remaining {remaining}).",
        )

    bill_number = f"SMP-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
    created_records: List[Dict[str, Any]] = []

    for item in normalized_items:
        prod: Optional[Product] = None
        if item["product_id"]:
            try:
                pid = uuid.UUID(str(item["product_id"]))
                prod = (await db.execute(select(Product).where(Product.id == pid))).scalar_one_or_none()
            except ValueError:
                prod = None
        if not prod and item["sku"]:
            prod = (await db.execute(select(Product).where(Product.sku == item["sku"]))).scalar_one_or_none()
        if not prod:
            raise HTTPException(status_code=404, detail=f"Product '{item['sku'] or item['product_id']}' not found.")

        # Deduct from AVAILABLE StockBalance rows (FIFO across batches)
        balances = (
            await db.execute(
                select(StockBalance)
                .where(
                    StockBalance.product_id == prod.id,
                    StockBalance.condition == "AVAILABLE",
                    StockBalance.location == "MAIN_STORE",
                    StockBalance.quantity > 0,
                )
                .order_by(StockBalance.updated_at.asc())
            )
        ).scalars().all()

        total_avail = sum((b.quantity for b in balances), Decimal("0"))
        if total_avail < item["quantity"]:
            raise HTTPException(
                status_code=400,
                detail=f"Insufficient stock for sample '{prod.name}' ({prod.sku}): available {float(total_avail)}, requested {float(item['quantity'])}.",
            )

        left = item["quantity"]
        primary_batch_id: Optional[uuid.UUID] = None
        for bal in balances:
            if left <= 0:
                break
            take = min(bal.quantity, left)
            if primary_batch_id is None:
                primary_batch_id = bal.batch_id
            issue_id = uuid.uuid4()
            await post_stock_movement(
                db,
                idempotency_key=f"SMP-{bill_number}-{prod.id}-{bal.batch_id}-{issue_id}",
                document_type="SAMPLE_ISSUE",
                source_id=issue_id,
                source_line_id=issue_id,
                product_id=prod.id,
                batch_id=bal.batch_id,
                condition="AVAILABLE",
                location="MAIN_STORE",
                quantity_delta=-take,
                unit_cost=Decimal("0.00"),
                user_id=actor_id,
            )
            left -= take

        rec = StaffSampleIssue(
            bill_number=bill_number,
            staff_user_id=staff_user.id,
            staff_name=staff_user.full_name,
            product_id=prod.id,
            sku=prod.sku,
            product_name=prod.name,
            batch_id=primary_batch_id,
            quantity=item["quantity"],
            source=(source or "BILLING").upper(),
            notes=notes or f"Sample product billed/issued to {staff_user.full_name}",
            issued_by=actor_id,
        )
        db.add(rec)
        created_records.append({
            "sku": prod.sku,
            "product_name": prod.name,
            "quantity": float(item["quantity"]),
        })

    db.add(
        AuditHistory(
            actor_id=actor_id,
            action="ISSUE_STAFF_SAMPLE",
            entity_type="STAFF_SAMPLE_ISSUE",
            entity_id=staff_user.id,
            after_state={
                "bill_number": bill_number,
                "staff_name": staff_user.full_name,
                "source": (source or "BILLING").upper(),
                "items": created_records,
            },
        )
    )
    await db.commit()

    new_taken = already_taken + requested_total
    return {
        "bill_number": bill_number,
        "staff_user_id": str(staff_user.id),
        "staff_name": staff_user.full_name,
        "source": (source or "BILLING").upper(),
        "type_label": "Sample Product",
        "samples_taken": new_taken,
        "sample_limit": sample_limit,
        "samples_remaining": max(0, sample_limit - new_taken),
        "items": created_records,
    }
