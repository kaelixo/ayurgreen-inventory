import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit import AuditHistory
from app.models.auth import User
from app.models.complimentary import ComplimentaryGiftIssue
from app.models.ledger import StockBalance
from app.models.product import Product
from app.services.ledger_service import post_stock_movement


async def list_complimentary_gifts(db: AsyncSession, limit: int = 100) -> List[Dict[str, Any]]:
    rows = (
        await db.execute(
            select(ComplimentaryGiftIssue)
            .order_by(ComplimentaryGiftIssue.created_at.desc())
            .limit(limit)
        )
    ).scalars().all()
    return [
        {
            "id": str(r.id),
            "bill_number": r.bill_number,
            "recipient_type": r.recipient_type,
            "recipient_name": r.recipient_name,
            "recipient_ref": r.recipient_ref or "",
            "care_of_staff_id": str(r.care_of_staff_id),
            "care_of_staff_name": r.care_of_staff_name,
            "product_id": str(r.product_id),
            "sku": r.sku,
            "product_name": r.product_name,
            "batch_id": str(r.batch_id) if r.batch_id else None,
            "quantity": float(r.quantity),
            "charge_amount": 0.0,
            "type_label": "Complimentary Gift",
            "notes": r.notes or "",
            "created_at": r.created_at.isoformat() if r.created_at else "",
        }
        for r in rows
    ]


async def issue_complimentary_gifts(
    db: AsyncSession,
    *,
    recipient_type: str,
    recipient_name: str,
    recipient_ref: Optional[str],
    care_of_staff_id: uuid.UUID,
    items: List[Dict[str, Any]],
    notes: Optional[str],
    actor_id: uuid.UUID,
) -> Dict[str, Any]:
    rtype = (recipient_type or "").strip().upper()
    if rtype not in ("CUSTOMER", "DRIVER"):
        raise HTTPException(status_code=400, detail="Recipient type must be CUSTOMER or DRIVER.")

    rname = (recipient_name or "").strip()
    if not rname:
        raise HTTPException(status_code=400, detail="Please enter the Customer or Driver name receiving the complimentary gift.")

    if not items:
        raise HTTPException(status_code=400, detail="Add at least one complimentary gift product.")

    care_staff = (await db.execute(select(User).where(User.id == care_of_staff_id))).scalar_one_or_none()
    if not care_staff or not care_staff.is_active:
        raise HTTPException(status_code=404, detail="Selected Care-of staff member not found or inactive.")

    bill_number = f"CMP-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
    created_items: List[Dict[str, Any]] = []

    for raw in items:
        qty = Decimal(str(raw.get("quantity") or 0))
        if qty <= 0:
            raise HTTPException(status_code=400, detail="Complimentary gift quantity must be greater than zero.")
        sku = str(raw.get("sku") or "").strip().upper()
        pid_raw = raw.get("product_id")
        prod: Optional[Product] = None
        if pid_raw:
            try:
                prod = (await db.execute(select(Product).where(Product.id == uuid.UUID(str(pid_raw))))).scalar_one_or_none()
            except ValueError:
                prod = None
        if not prod and sku:
            prod = (await db.execute(select(Product).where(Product.sku == sku))).scalar_one_or_none()
        if not prod:
            raise HTTPException(status_code=404, detail=f"Product '{sku or pid_raw}' not found.")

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
        if total_avail < qty:
            raise HTTPException(
                status_code=400,
                detail=f"Insufficient stock for complimentary gift '{prod.name}' ({prod.sku}): available {float(total_avail)}, requested {float(qty)}.",
            )

        left = qty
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
                idempotency_key=f"CMP-{bill_number}-{prod.id}-{bal.batch_id}-{issue_id}",
                document_type="COMPLIMENTARY_GIFT",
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

        rec = ComplimentaryGiftIssue(
            bill_number=bill_number,
            recipient_type=rtype,
            recipient_name=rname[:150],
            recipient_ref=(recipient_ref or "").strip()[:150] or None,
            care_of_staff_id=care_staff.id,
            care_of_staff_name=care_staff.full_name,
            product_id=prod.id,
            sku=prod.sku,
            product_name=prod.name,
            batch_id=primary_batch_id,
            quantity=qty,
            notes=notes or f"Complimentary gift (Free ₹0) to {rtype.title()} {rname} C/O {care_staff.full_name}",
            issued_by=actor_id,
        )
        db.add(rec)
        created_items.append({
            "sku": prod.sku,
            "product_name": prod.name,
            "quantity": float(qty),
        })

    db.add(
        AuditHistory(
            actor_id=actor_id,
            action="ISSUE_COMPLIMENTARY_GIFT",
            entity_type="COMPLIMENTARY_GIFT_ISSUE",
            entity_id=care_staff.id,
            after_state={
                "bill_number": bill_number,
                "recipient_type": rtype,
                "recipient_name": rname,
                "care_of_staff_name": care_staff.full_name,
                "charge_amount": 0.0,
                "items": created_items,
            },
        )
    )
    await db.commit()

    return {
        "bill_number": bill_number,
        "recipient_type": rtype,
        "recipient_name": rname,
        "recipient_ref": (recipient_ref or "").strip(),
        "care_of_staff_id": str(care_staff.id),
        "care_of_staff_name": care_staff.full_name,
        "charge_amount": 0.0,
        "type_label": "Complimentary Gift",
        "items": created_items,
    }
