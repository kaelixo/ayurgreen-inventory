import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user, user_has_role
from app.core.database import get_db
from app.core.security import get_password_hash
from app.core.clock import local_today
from app.models.audit import AuditHistory
from app.models.auth import User
from app.models.cash_bill import CashBill
from app.models.shareholder import Shareholder
from app.schemas.auth import UserCreate
from app.services.auth_service import create_user

router = APIRouter(prefix="/shareholders", tags=["Shareholders Dashboard"])


def _require_super_admin(user: User = Depends(get_current_user)) -> User:
    if not user_has_role(user, "SUPER_ADMIN"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only Super Admin can manage shareholders.",
        )
    return user


def _bill_paid_amount(bill: CashBill) -> Decimal:
    try:
        return Decimal(str((bill.details or {}).get("amount", "0")))
    except Exception:
        return Decimal("0.00")


async def _compute_total_paid_sales(db: AsyncSession, period: str = "all") -> Decimal:
    bills = (
        await db.execute(select(CashBill).where(CashBill.paid_at.is_not(None)))
    ).scalars().all()

    today = local_today()
    total = Decimal("0.00")
    for bill in bills:
        if not bill.paid_at:
            continue
        paid_dt = bill.paid_at
        if paid_dt.tzinfo is None:
            paid_dt = paid_dt.replace(tzinfo=timezone.utc)
        paid_local_date = paid_dt.astimezone(timezone(timedelta(hours=5, minutes=30))).date()
        if period == "today" and paid_local_date != today:
            continue
        if period == "month" and (paid_local_date.year != today.year or paid_local_date.month != today.month):
            continue
        total += _bill_paid_amount(bill)
    return total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


async def _auto_recalc_shares(db: AsyncSession) -> None:
    rows = (
        await db.execute(select(Shareholder).where(Shareholder.is_active.is_(True)))
    ).scalars().all()
    total_inv = sum((Decimal(str(r.investment_amount or 0)) for r in rows), Decimal("0.00"))
    if total_inv <= 0:
        return
    for r in rows:
        pct = (Decimal(str(r.investment_amount or 0)) * Decimal("100") / total_inv).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        r.share_percent = pct
    await db.commit()


class ShareholderCreate(BaseModel):
    full_name: str = Field(..., min_length=1, max_length=120)
    username: str = Field(..., min_length=3, max_length=60)
    password: str = Field(..., min_length=6, max_length=128)
    email: Optional[str] = Field(default=None, max_length=150)
    phone: Optional[str] = Field(default=None, max_length=30)
    investment_amount: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    share_percent: Optional[Decimal] = Field(default=None, ge=Decimal("0.00"), le=Decimal("100.00"))
    auto_calculate_percent: bool = True
    can_view_dashboard: bool = True
    notes: Optional[str] = None


class ShareholderUpdate(BaseModel):
    full_name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    email: Optional[str] = Field(default=None, max_length=150)
    phone: Optional[str] = Field(default=None, max_length=30)
    investment_amount: Optional[Decimal] = Field(default=None, ge=Decimal("0.00"))
    share_percent: Optional[Decimal] = Field(default=None, ge=Decimal("0.00"), le=Decimal("100.00"))
    auto_calculate_percent: bool = False
    can_view_dashboard: Optional[bool] = None
    is_active: Optional[bool] = None
    new_password: Optional[str] = Field(default=None, min_length=6, max_length=128)
    notes: Optional[str] = None


def _serialize_admin(sh: Shareholder, username: str, total_sales: Decimal) -> Dict[str, Any]:
    pct = Decimal(str(sh.share_percent or 0))
    income = (total_sales * pct / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return {
        "id": str(sh.id),
        "user_id": str(sh.user_id),
        "username": username,
        "full_name": sh.full_name,
        "email": sh.email,
        "phone": sh.phone,
        "investment_amount": float(sh.investment_amount or 0),
        "share_percent": float(pct),
        "income": float(income),
        "can_view_dashboard": bool(sh.can_view_dashboard),
        "is_active": bool(sh.is_active),
        "notes": sh.notes,
        "created_at": sh.created_at.isoformat() if sh.created_at else None,
    }


@router.get("/me")
async def get_my_shareholder_dashboard(
    period: str = Query("all", pattern="^(today|month|all)$"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Shareholder-private endpoint.
    Returns ONLY the logged-in shareholder's share percentage and calculated income.
    """
    sh = (
        await db.execute(select(Shareholder).where(Shareholder.user_id == current_user.id))
    ).scalar_one_or_none()
    if not sh or not sh.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No active shareholder profile is linked to this account.",
        )
    if not sh.can_view_dashboard:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your shareholder dashboard access is currently disabled by Super Admin.",
        )

    total_sales = await _compute_total_paid_sales(db, period=period)
    pct = Decimal(str(sh.share_percent or 0))
    income = (total_sales * pct / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    return {
        "full_name": sh.full_name,
        "share_percent": float(pct),
        "income": float(income),
        "period": period,
        "can_view_dashboard": True,
    }


@router.get("")
async def list_shareholders(
    period: str = Query("all", pattern="^(today|month|all)$"),
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(_require_super_admin),
):
    """Super Admin list of all shareholders with investment, share %, and computed income."""
    rows = (
        await db.execute(select(Shareholder).order_by(Shareholder.created_at.desc()))
    ).scalars().all()
    total_sales = await _compute_total_paid_sales(db, period=period)

    user_ids = [r.user_id for r in rows]
    usernames: Dict[uuid.UUID, str] = {}
    if user_ids:
        users = (await db.execute(select(User).where(User.id.in_(user_ids)))).scalars().all()
        usernames = {u.id: u.username for u in users}

    items = [_serialize_admin(r, usernames.get(r.user_id, "-"), total_sales) for r in rows]
    total_investment = sum(i["investment_amount"] for i in items if i["is_active"])
    total_percent = sum(i["share_percent"] for i in items if i["is_active"])

    return {
        "period": period,
        "total_sales": float(total_sales),
        "total_shareholders": len([i for i in items if i["is_active"]]),
        "total_investment": round(total_investment, 2),
        "total_share_percent": round(total_percent, 2),
        "items": items,
    }


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_shareholder(
    data: ShareholderCreate,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(_require_super_admin),
):
    """Create a shareholder profile and linked SHAREHOLDER login account."""
    existing_user = (
        await db.execute(select(User).where(User.username == data.username.strip()))
    ).scalar_one_or_none()
    if existing_user:
        raise HTTPException(status_code=409, detail=f"Username '{data.username}' already exists.")

    safe_email = (data.email or "").strip() or f"{data.username.strip().lower()}@shareholder.ayurgreen.local"
    linked_user = await create_user(
        db,
        UserCreate(
            username=data.username.strip(),
            password=data.password,
            full_name=data.full_name.strip(),
            email=safe_email,
            role_names=["SHAREHOLDER"],
            branch="MAIN_BRANCH",
        ),
    )

    sh = Shareholder(
        id=uuid.uuid4(),
        user_id=linked_user.id,
        full_name=data.full_name.strip(),
        email=(data.email or "").strip() or None,
        phone=(data.phone or "").strip() or None,
        investment_amount=data.investment_amount,
        share_percent=data.share_percent if data.share_percent is not None else Decimal("0.00"),
        can_view_dashboard=data.can_view_dashboard,
        is_active=True,
        notes=(data.notes or "").strip() or None,
        created_by=admin.id,
    )
    db.add(sh)
    db.add(AuditHistory(
        actor_id=admin.id,
        action="CREATE_SHAREHOLDER",
        entity_type="SHAREHOLDER",
        entity_id=sh.id,
        after_state={"full_name": sh.full_name, "investment_amount": str(sh.investment_amount), "can_view_dashboard": sh.can_view_dashboard},
    ))
    await db.commit()
    await db.refresh(sh)

    if data.auto_calculate_percent or data.share_percent is None:
        await _auto_recalc_shares(db)
        await db.refresh(sh)

    total_sales = await _compute_total_paid_sales(db, period="all")
    return _serialize_admin(sh, linked_user.username, total_sales)


@router.patch("/{sh_id}")
async def update_shareholder(
    sh_id: uuid.UUID,
    data: ShareholderUpdate,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(_require_super_admin),
):
    sh = (await db.execute(select(Shareholder).where(Shareholder.id == sh_id))).scalar_one_or_none()
    if not sh:
        raise HTTPException(status_code=404, detail="Shareholder not found.")

    linked_user = (await db.execute(select(User).where(User.id == sh.user_id))).scalar_one_or_none()

    if data.full_name is not None:
        sh.full_name = data.full_name.strip()
        if linked_user:
            linked_user.full_name = sh.full_name
    if data.email is not None:
        sh.email = data.email.strip() or None
    if data.phone is not None:
        sh.phone = data.phone.strip() or None
    if data.investment_amount is not None:
        sh.investment_amount = data.investment_amount
    if data.share_percent is not None:
        sh.share_percent = data.share_percent
    if data.can_view_dashboard is not None:
        sh.can_view_dashboard = data.can_view_dashboard
    if data.is_active is not None:
        sh.is_active = data.is_active
        if linked_user:
            linked_user.is_active = data.is_active
    if data.notes is not None:
        sh.notes = data.notes.strip() or None
    if data.new_password and linked_user:
        linked_user.hashed_password = get_password_hash(data.new_password)

    db.add(AuditHistory(
        actor_id=admin.id,
        action="UPDATE_SHAREHOLDER",
        entity_type="SHAREHOLDER",
        entity_id=sh.id,
        after_state={"full_name": sh.full_name, "investment_amount": str(sh.investment_amount), "share_percent": str(sh.share_percent), "can_view_dashboard": sh.can_view_dashboard},
    ))
    await db.commit()
    await db.refresh(sh)

    if data.auto_calculate_percent:
        await _auto_recalc_shares(db)
        await db.refresh(sh)

    total_sales = await _compute_total_paid_sales(db, period="all")
    return _serialize_admin(sh, linked_user.username if linked_user else "-", total_sales)


@router.delete("/{sh_id}")
async def delete_shareholder(
    sh_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(_require_super_admin),
):
    sh = (await db.execute(select(Shareholder).where(Shareholder.id == sh_id))).scalar_one_or_none()
    if not sh:
        raise HTTPException(status_code=404, detail="Shareholder not found.")

    linked_user = (await db.execute(select(User).where(User.id == sh.user_id))).scalar_one_or_none()
    if linked_user:
        linked_user.is_active = False

    name = sh.full_name
    await db.delete(sh)
    db.add(AuditHistory(
        actor_id=admin.id,
        action="DELETE_SHAREHOLDER",
        entity_type="SHAREHOLDER",
        entity_id=sh_id,
        after_state={"full_name": name, "deleted": True},
    ))
    await db.commit()
    await _auto_recalc_shares(db)
    return {"id": str(sh_id), "deleted": True, "message": f"Shareholder '{name}' removed."}
