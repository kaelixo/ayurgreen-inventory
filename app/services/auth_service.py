import json
import uuid
from typing import List, Optional, Dict
from datetime import datetime, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, or_
from fastapi import HTTPException, status

from app.models.auth import User, Role, Permission, RolePermission, UserRole, ApprovalRequest, UserProfile, RolePermissionMatrix, UserExtraPermission
from app.models.audit import AuditHistory
from app.core.security import get_password_hash, verify_password, create_access_token
from app.core.rbac import (
    DEFAULT_ROLE_MATRICES,
    ROLE_CODE_TO_LABEL,
    EXTRA_MODULE_KEY_SET,
    normalize_role_code,
    get_role_display_name,
    get_access_scope_label,
)
from app.schemas.auth import UserCreate, UserLogin, ApprovalRequestCreate, ApprovalDecision

# System Role definitions
ROLES_CONFIG = {
    "SUPER_ADMIN": [
        ("categories", ["view", "create", "edit_draft", "approve", "post", "export", "deactivate"]),
        ("units", ["view", "create", "edit_draft", "approve", "post", "export"]),
        ("products", ["view", "create", "edit_draft", "approve", "post", "export", "deactivate"]),
        ("prices", ["view", "create", "edit_draft", "approve", "post"]),
        ("purchase_orders", ["view", "create", "edit_draft", "approve", "post", "export"]),
        ("receipts", ["view", "create", "edit_draft", "approve", "post"]),
        ("stock_adjustments", ["view", "create", "edit_draft", "approve", "post"]),
        ("reports", ["view", "export"]),
        ("super_admin", ["view", "create", "edit_draft", "approve", "post", "export", "deactivate"]),
    ],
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
    "INVENTORY_MANAGER": [
        ("categories", ["view", "create", "edit_draft", "export"]),
        ("units", ["view", "create", "edit_draft", "export"]),
        ("products", ["view", "create", "edit_draft", "export"]),
        ("purchase_orders", ["view", "create", "edit_draft", "export"]),
        ("receipts", ["view", "create", "edit_draft", "approve", "post"]),
        ("stock_adjustments", ["view", "create", "edit_draft", "export"]),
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
    "BILLING_STAFF": [
        ("categories", ["view"]),
        ("products", ["view"]),
        ("prices", ["view"]),
        ("receipts", ["view", "create", "edit_draft"]),
        ("reports", ["view", "export"]),
    ],
    "CASHIER": [
        ("categories", ["view"]),
        ("products", ["view"]),
        ("prices", ["view"]),
        ("receipts", ["view", "create", "edit_draft", "approve", "post"]),
        ("reports", ["view", "export"]),
    ],
    "DELIVERY_STAFF": [
        ("products", ["view"]),
        ("receipts", ["view"]),
        ("reports", ["view", "export"]),
    ],
    "ENTRY_STAFF": [
        ("reports", ["view", "export"]),
    ],
    "SHAREHOLDER": [],
    "GUIDE": [
        ("products", ["view"]),
        ("reports", ["view"]),
    ],
    "DOCTOR": [
        ("products", ["view"]),
        ("reports", ["view", "export"]),
    ],
    "ACCOUNTS": [
        ("categories", ["view"]),
        ("products", ["view"]),
        ("purchase_orders", ["view", "approve", "export"]),
        ("receipts", ["view", "approve"]),
        ("stock_adjustments", ["view", "approve", "export"]),
        ("reports", ["view", "export"]),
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

    for role_code, matrix in DEFAULT_ROLE_MATRICES.items():
        existing_matrix = (await db.execute(
            select(RolePermissionMatrix).where(RolePermissionMatrix.role_name == role_code)
        )).scalar_one_or_none()
        if not existing_matrix:
            db.add(RolePermissionMatrix(role_name=role_code, matrix_json=json.dumps(matrix)))

    await db.commit()

async def get_role_matrix(db: AsyncSession, role_name_or_label: str) -> List[Dict[str, str]]:
    """Return the persisted UI permission matrix for a role, falling back to defaults."""
    code = normalize_role_code(role_name_or_label)
    row = (await db.execute(
        select(RolePermissionMatrix).where(RolePermissionMatrix.role_name == code)
    )).scalar_one_or_none()
    if row:
        try:
            return json.loads(row.matrix_json)
        except Exception:
            pass
    return list(DEFAULT_ROLE_MATRICES.get(code, DEFAULT_ROLE_MATRICES["BILLING_READER"]))

async def get_all_role_matrices(db: AsyncSession) -> Dict[str, List[Dict[str, str]]]:
    """Return all role permission matrices keyed by display label."""
    result: Dict[str, List[Dict[str, str]]] = {}
    rows = (await db.execute(select(RolePermissionMatrix))).scalars().all()
    by_code = {r.role_name: json.loads(r.matrix_json) for r in rows}
    for code, default_rows in DEFAULT_ROLE_MATRICES.items():
        label = get_role_display_name(code)
        result[label] = by_code.get(code, default_rows)
    return result

async def save_role_matrix(
    db: AsyncSession,
    role_name_or_label: str,
    matrix_rows: List[Dict[str, str]]
) -> List[Dict[str, str]]:
    """Persist updated permission matrix for a role."""
    code = normalize_role_code(role_name_or_label)
    row = (await db.execute(
        select(RolePermissionMatrix).where(RolePermissionMatrix.role_name == code)
    )).scalar_one_or_none()
    serialized = json.dumps(matrix_rows)
    if row:
        row.matrix_json = serialized
    else:
        db.add(RolePermissionMatrix(role_name=code, matrix_json=serialized))
    await db.commit()
    return matrix_rows

async def record_user_login(db: AsyncSession, user_id: uuid.UUID) -> None:
    """Update last_login_at timestamp in UserProfile."""
    profile = (await db.execute(
        select(UserProfile).where(UserProfile.user_id == user_id)
    )).scalar_one_or_none()
    now = datetime.now(timezone.utc)
    if profile:
        profile.last_login_at = now
    else:
        db.add(UserProfile(user_id=user_id, last_login_at=now))
    await db.commit()

def _normalize_extra_modules(modules: Optional[List[str]]) -> List[str]:
    seen = set()
    cleaned: List[str] = []
    for item in modules or []:
        key = (item or "").strip().lower()
        if key in EXTRA_MODULE_KEY_SET and key not in seen:
            seen.add(key)
            cleaned.append(key)
    return cleaned

async def get_user_extra_modules(db: AsyncSession, user_id: uuid.UUID) -> List[str]:
    """Return per-user extra session module keys granted to a user."""
    row = (await db.execute(
        select(UserExtraPermission).where(UserExtraPermission.user_id == user_id)
    )).scalar_one_or_none()
    if not row:
        return []
    try:
        return _normalize_extra_modules(json.loads(row.modules_json))
    except Exception:
        return []

async def set_user_extra_modules(db: AsyncSession, user_id: uuid.UUID, modules: List[str]) -> List[str]:
    """Persist per-user extra session module overrides."""
    cleaned = _normalize_extra_modules(modules)
    serialized = json.dumps(cleaned)
    row = (await db.execute(
        select(UserExtraPermission).where(UserExtraPermission.user_id == user_id)
    )).scalar_one_or_none()
    if row:
        row.modules_json = serialized
    else:
        db.add(UserExtraPermission(user_id=user_id, modules_json=serialized))
    await db.commit()
    return cleaned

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
    identifier = creds.username.strip()
    user = (await db.execute(
        select(User).where(or_(User.username == identifier, User.email == identifier))
    )).scalar_one_or_none()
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
