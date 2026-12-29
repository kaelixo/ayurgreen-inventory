import uuid
from typing import List, Optional
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from fastapi import HTTPException, status

from app.models.supplier import Supplier
from app.models.audit import AuditHistory
from app.schemas.supplier import SupplierCreate, SupplierUpdate, SupplierBlacklist

def normalize_text(text: str) -> str:
    return " ".join(text.strip().lower().split())

async def create_supplier(
    db: AsyncSession,
    data: SupplierCreate,
    user_id: uuid.UUID
) -> Supplier:
    # 1. Check code uniqueness (if auto-generated SUP-XXXX collides with an inactive/existing row, advance sequence)
    code_to_use = data.code
    existing_code = (await db.execute(
        select(Supplier).where(Supplier.code == code_to_use)
    )).scalar_one_or_none()
    if existing_code:
        if code_to_use.startswith("SUP-") and code_to_use[4:].isdigit():
            all_codes = set((await db.execute(select(Supplier.code))).scalars().all())
            seq = 1
            while f"SUP-{seq:04d}" in all_codes:
                seq += 1
            code_to_use = f"SUP-{seq:04d}"
        else:
            raise HTTPException(status_code=409, detail=f"Supplier with code '{data.code}' already exists.")

    # 2. Check normalized name uniqueness
    norm_name = normalize_text(data.name)
    existing_name = (await db.execute(
        select(Supplier).where(Supplier.normalized_name == norm_name)
    )).scalar_one_or_none()
    if existing_name:
        raise HTTPException(status_code=409, detail=f"Supplier with similar name '{data.name}' already exists.")

    # 3. Check GST uniqueness if provided
    if data.gst_number:
        gst_clean = data.gst_number.strip().upper()
        existing_gst = (await db.execute(
            select(Supplier).where(Supplier.gst_number == gst_clean)
        )).scalar_one_or_none()
        if existing_gst:
            raise HTTPException(status_code=409, detail=f"Supplier with GST '{gst_clean}' already registered.")

    supplier = Supplier(
        code=code_to_use,
        name=data.name.strip(),
        normalized_name=norm_name,
        contact_person=data.contact_person,
        phone=data.phone,
        email=data.email,
        address=data.address,
        gst_number=data.gst_number.strip().upper() if data.gst_number else None,
        pan_number=data.pan_number,
        payment_terms_days=data.payment_terms_days,
        is_active=True,
        is_blacklisted=False,
        created_by=user_id
    )
    db.add(supplier)
    await db.flush()

    db.add(AuditHistory(
        actor_id=user_id,
        action="CREATE",
        entity_type="SUPPLIER",
        entity_id=supplier.id,
        after_state={"code": supplier.code, "name": supplier.name}
    ))
    await db.commit()
    await db.refresh(supplier)
    return supplier

async def get_suppliers(
    db: AsyncSession,
    include_inactive: bool = False,
    include_blacklisted: bool = True
) -> List[Supplier]:
    stmt = select(Supplier)
    if not include_inactive:
        stmt = stmt.where(Supplier.is_active == True)
    if not include_blacklisted:
        stmt = stmt.where(Supplier.is_blacklisted == False)
    stmt = stmt.order_by(Supplier.name.asc())
    result = await db.execute(stmt)
    return list(result.scalars().all())

async def update_supplier(
    db: AsyncSession,
    supplier_id: uuid.UUID,
    data: SupplierUpdate,
    user_id: uuid.UUID
) -> Supplier:
    supplier = (await db.execute(select(Supplier).where(Supplier.id == supplier_id))).scalar_one_or_none()
    if not supplier:
        raise HTTPException(status_code=404, detail="Supplier not found.")

    before = {"name": supplier.name, "is_active": supplier.is_active}
    if data.name:
        supplier.name = data.name.strip()
        supplier.normalized_name = normalize_text(data.name)
    if data.contact_person is not None:
        supplier.contact_person = data.contact_person
    if data.phone is not None:
        supplier.phone = data.phone
    if data.email is not None:
        supplier.email = data.email
    if data.address is not None:
        supplier.address = data.address
    if data.gst_number is not None:
        supplier.gst_number = data.gst_number.strip().upper()
    if data.payment_terms_days is not None:
        supplier.payment_terms_days = data.payment_terms_days

    db.add(AuditHistory(
        actor_id=user_id,
        action="UPDATE",
        entity_type="SUPPLIER",
        entity_id=supplier.id,
        before_state=before,
        after_state={"name": supplier.name}
    ))
    await db.commit()
    await db.refresh(supplier)
    return supplier

async def blacklist_supplier(
    db: AsyncSession,
    supplier_id: uuid.UUID,
    data: SupplierBlacklist,
    user_id: uuid.UUID
) -> Supplier:
    supplier = (await db.execute(select(Supplier).where(Supplier.id == supplier_id))).scalar_one_or_none()
    if not supplier:
        raise HTTPException(status_code=404, detail="Supplier not found.")
    if supplier.is_blacklisted:
        raise HTTPException(status_code=400, detail="Supplier is already blacklisted.")

    supplier.is_blacklisted = True
    supplier.blacklist_reason = data.reason

    db.add(AuditHistory(
        actor_id=user_id,
        action="BLACKLIST",
        entity_type="SUPPLIER",
        entity_id=supplier.id,
        after_state={"blacklist_reason": data.reason}
    ))
    await db.commit()
    await db.refresh(supplier)
    return supplier
