import uuid
from typing import List, Optional
from datetime import datetime, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from fastapi import HTTPException, status

from app.models.auth import User, Role, Permission, RolePermission, UserRole, ApprovalRequest
from app.models.audit import AuditHistory
from app.core.security import get_password_hash, verify_password, create_access_token
from app.schemas.auth import UserCreate, UserLogin, ApprovalRequestCreate, ApprovalDecision

# System Role definitions
ROLES_CONFIG = {
    "MANAGER": [
        ("categories", ["view", "create", "edit_draft", "approve", "post", "export", "deactivate"]),
        ("units", ["view", "create", "edit_draft", "approve", "post", "export"]),
        ("products", ["view", "create", "edit_draft", "approve", "post", "export", "deactivate"]),
        ("prices", ["view", "create", "edit_draft", "approve", "post"]),
        ("purchase_orders", ["view", "create", "edit_draft", "approve", "post", "export"]),
        ("receipts", ["view", "create", "edit_draft", "approve", "post"]),
        ("stock_adjustments", ["view", "create", "edit_draft", "approve", "post"]),
        ("reports", ["view", "export"]),
    ],
    "PURCHASE_MANAGER": [
        ("categories", ["view"]),
        ("units", ["view"]),
        ("products", ["view"]),
        ("purchase_orders", ["view", "create", "edit_draft", "approve", "export"]),
        ("receipts", ["view", "create", "edit_draft"]),
        ("reports", ["view", "export"]),
    ],
    "INVENTORY_STAFF": [
        ("categories", ["view"]),
        ("units", ["view"]),
        ("products", ["view", "create", "edit_draft"]),
        ("purchase_orders", ["view", "create", "edit_draft"]),
        ("receipts", ["view", "create", "edit_draft"]),
        ("stock_adjustments", ["view", "create", "edit_draft"]),
    ],
    "BILLING_READER": [
        ("categories", ["view"]),
        ("products", ["view"]),
        ("prices", ["view"]), # View only! CANNOT create, edit or approve prices
        ("receipts", ["view"]),
    ]
}

async def seed_roles_and_permissions(db: AsyncSession):
    """Idempotently seeds default roles and permissions."""
    for role_name, res_actions in ROLES_CONFIG.items():
        role = (await db.execute(select(Role).where(Role.name == role_name))).scalar_one_or_none()
        if not role:
            role = Role(name=role_name, description=f"Standard {role_name} role")
            db.add(role)
            await db.flush()

        for resource, actions in res_actions:
            for act in actions:
                perm = (await db.execute(
                    select(Permission).where(Permission.resource == resource, Permission.action == act)
                )).scalar_one_or_none()
                if not perm:
                    perm = Permission(resource=resource, action=act, description=f"{act} on {resource}")
                    db.add(perm)
                    await db.flush()
                
                # Link role and perm
                role_perm = (await db.execute(
                    select(RolePermission).where(RolePermission.role_id == role.id, RolePermission.permission_id == perm.id)
                )).scalar_one_or_none()
                if not role_perm:
                    db.add(RolePermission(role_id=role.id, permission_id=perm.id))
    
    await db.commit()

async def create_user(db: AsyncSession, data: UserCreate) -> User:
    existing = (await db.execute(select(User).where(User.username == data.username))).scalar_one_or_none()
    if existing:
        raise HTTPException(status_code=409, detail=f"Username '{data.username}' already exists.")

    hashed_pw = get_password_hash(data.password)
    user = User(
        username=data.username,
        email=data.email,
        full_name=data.full_name,
        hashed_password=hashed_pw,
        is_active=True,
        branch=data.branch
    )
    db.add(user)
    await db.flush()

    for role_name in data.role_names:
        role = (await db.execute(select(Role).where(Role.name == role_name))).scalar_one_or_none()
        if role:
            db.add(UserRole(user_id=user.id, role_id=role.id))

    await db.commit()
    await db.refresh(user)
    return user

async def authenticate_user(db: AsyncSession, creds: UserLogin) -> User:
    user = (await db.execute(select(User).where(User.username == creds.username))).scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid username or password")
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="User account is deactivated")
    if not verify_password(creds.password, user.hashed_password):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid username or password")
    return user

async def create_approval_request(
    db: AsyncSession,
    data: ApprovalRequestCreate,
    user_id: uuid.UUID
) -> ApprovalRequest:
    req = ApprovalRequest(
        entity_type=data.entity_type,
        entity_id=data.entity_id,
        entity_version=data.entity_version,
        reason=data.reason,
        status="PENDING",
        requester_id=user_id
    )
    db.add(req)
    await db.commit()
    await db.refresh(req)
    return req

async def decide_approval_request(
    db: AsyncSession,
    request_id: uuid.UUID,
    decision: ApprovalDecision,
    reviewer_id: uuid.UUID
) -> ApprovalRequest:
    req = (await db.execute(select(ApprovalRequest).where(ApprovalRequest.id == request_id))).scalar_one_or_none()
    if not req:
        raise HTTPException(status_code=404, detail="Approval request not found.")
    if req.status != "PENDING":
        raise HTTPException(status_code=400, detail=f"Request is already in '{req.status}' state.")

    req.status = "APPROVED" if decision.approved else "REJECTED"
    req.reviewer_id = reviewer_id
    req.decision_note = decision.decision_note
    req.decided_at = datetime.now(timezone.utc)

    # Log in audit history
    audit = AuditHistory(
        actor_id=reviewer_id,
        action=req.status,
        entity_type=req.entity_type,
        entity_id=req.entity_id,
        source_reference=str(req.id),
        after_state={"status": req.status, "version": req.entity_version}
    )
    db.add(audit)
    await db.commit()
    await db.refresh(req)
    return req
