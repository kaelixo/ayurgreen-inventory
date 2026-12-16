import json
import uuid
from datetime import timedelta
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete
from sqlalchemy.exc import IntegrityError

from app.core.config import settings
from app.core.database import get_db
from app.core import login_limiter
from app.core.security import create_access_token, get_password_hash
from app.core.rbac import (
    get_primary_role_code,
    get_role_display_name,
    get_access_scope_label,
    normalize_role_code,
)
from app.api.dependencies import (
    get_current_user,
    require_permission,
    require_super_admin_session,
    SUPER_ADMIN_COOKIE_NAME,
    MANAGER_COOKIE_NAME,
    user_has_any_role,
)
from app.models.auth import User, Role, UserRole, UserProfile, UserExtraPermission, ApprovalRequest
from app.schemas.auth import (
    TokenResponse,
    PortalLoginRequest,
    PortalLoginResponse,
    UserCreate,
    UserOut,
    ApprovalRequestCreate,
    ApprovalDecision,
    ApprovalRequestOut,
    AdminUserCreateRequest,
    AdminUserUpdateRequest,
    AdminUserSummary,
    RoleMatrixUpdateRequest,
)
from app.services.auth_service import (
    create_user,
    authenticate_user,
    create_approval_request,
    decide_approval_request,
    get_all_role_matrices,
    save_role_matrix,
    record_user_login,
    get_user_extra_modules,
    set_user_extra_modules,
)
from app.schemas.auth import UserLogin

router = APIRouter(prefix="/auth", tags=["Authentication & Access"])


async def _authenticate_limited(request: Request, db: AsyncSession, creds: UserLogin) -> User:
    """authenticate_user with a per IP + username limit on failed attempts."""
    client_ip = request.client.host if request.client else "unknown"
    login_limiter.check_allowed(client_ip, creds.username)
    try:
        user = await authenticate_user(db, creds)
    except HTTPException as exc:
        if exc.status_code == status.HTTP_401_UNAUTHORIZED:
            login_limiter.record_failure(client_ip, creds.username)
        raise
    login_limiter.record_success(client_ip, creds.username)
    return user

@router.post("/login", response_model=TokenResponse)
async def login(
    request: Request,
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: AsyncSession = Depends(get_db)
):
    creds = UserLogin(username=form_data.username, password=form_data.password)
    user = await _authenticate_limited(request, db, creds)
    access_token = create_access_token(data={"sub": user.username, "user_id": str(user.id)})
    return TokenResponse(access_token=access_token)

async def _issue_portal_session(
    request: Request,
    payload: PortalLoginRequest,
    response: Response,
    db: AsyncSession,
    cookie_name: str,
    scope: str,
    allowed_roles: Optional[tuple[str, ...]],
    denied_message: str,
) -> PortalLoginResponse:
    """Authenticate a portal user, check role membership, and set an HttpOnly JWT cookie."""
    user = await _authenticate_limited(request, db, UserLogin(username=payload.username, password=payload.password))
    if allowed_roles is not None and not user_has_any_role(user, allowed_roles):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=denied_message)

    await record_user_login(db, user.id)
    expires_delta = timedelta(days=7) if payload.remember_me else timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    access_token = create_access_token(
        data={"sub": user.username, "user_id": str(user.id), "scope": scope},
        expires_delta=expires_delta
    )
    response.set_cookie(
        key=cookie_name,
        value=access_token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        max_age=int(expires_delta.total_seconds()),
        path="/"
    )
    if cookie_name == MANAGER_COOKIE_NAME and user_has_any_role(user, ("SUPER_ADMIN",)):
        sa_token = create_access_token(
            data={"sub": user.username, "user_id": str(user.id), "scope": "super_admin"},
            expires_delta=expires_delta
        )
        response.set_cookie(
            key=SUPER_ADMIN_COOKIE_NAME,
            value=sa_token,
            httponly=True,
            secure=settings.cookie_secure,
            samesite="lax",
            max_age=int(expires_delta.total_seconds()),
            path="/"
        )
    return PortalLoginResponse(access_token=access_token, user=user)

@router.post("/super-admin/login", response_model=PortalLoginResponse)
async def super_admin_login(
    request: Request,
    payload: PortalLoginRequest,
    response: Response,
    db: AsyncSession = Depends(get_db)
):
    """Authenticate a Super Admin user and set an HttpOnly session cookie."""
    return await _issue_portal_session(
        request,
        payload,
        response,
        db,
        cookie_name=SUPER_ADMIN_COOKIE_NAME,
        scope="super_admin",
        allowed_roles=("SUPER_ADMIN",),
        denied_message="Access denied: Super Admin privileges required."
    )

@router.post("/super-admin/logout")
async def super_admin_logout(response: Response):
    """Clear the Super Admin session cookie."""
    response.delete_cookie(key=SUPER_ADMIN_COOKIE_NAME, path="/")
    response.delete_cookie(key=MANAGER_COOKIE_NAME, path="/")
    return {"status": "logged_out"}

@router.post("/manager/login", response_model=PortalLoginResponse)
@router.post("/portal/login", response_model=PortalLoginResponse)
async def workspace_login(
    request: Request,
    payload: PortalLoginRequest,
    response: Response,
    db: AsyncSession = Depends(get_db)
):
    """Authenticate any active user (manager or staff) into their role-permitted workspace."""
    return await _issue_portal_session(
        request,
        payload,
        response,
        db,
        cookie_name=MANAGER_COOKIE_NAME,
        scope="workspace",
        allowed_roles=None,
        denied_message="Access denied."
    )

@router.post("/manager/logout")
@router.post("/portal/logout")
async def workspace_logout(response: Response):
    """Clear the workspace session cookie."""
    response.delete_cookie(key=MANAGER_COOKIE_NAME, path="/")
    response.delete_cookie(key=SUPER_ADMIN_COOKIE_NAME, path="/")
    return {"status": "logged_out"}

def _format_user_summary(
    user: User,
    profile: Optional[UserProfile],
    idx: int,
    extra_modules: Optional[List[str]] = None
) -> AdminUserSummary:
    role_code = get_primary_role_code(user)
    role_label = get_role_display_name(role_code)
    extras = extra_modules or []
    last_activity = "Never signed in"
    if profile and profile.last_login_at:
        last_activity = profile.last_login_at.strftime("%d %b %Y · %H:%M")
    return AdminUserSummary(
        id=user.id,
        user_code=f"USR-{idx:03d}",
        username=user.username,
        full_name=user.full_name,
        email=user.email,
        role=role_label,
        role_code=role_code,
        access=get_access_scope_label(role_code, extras),
        extra_modules=extras,
        status="Active" if user.is_active else "Deactivated",
        is_active=user.is_active,
        phone=profile.phone if profile else None,
        staff_ref=profile.staff_ref if profile else None,
        last_activity=last_activity,
    )

@router.get("/admin/users", response_model=List[AdminUserSummary])
async def list_admin_users(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_super_admin_session)
):
    users = list((await db.execute(select(User).order_by(User.created_at.asc()))).scalars().all())
    profiles = {
        p.user_id: p
        for p in (await db.execute(select(UserProfile))).scalars().all()
    }
    extras_map = {
        e.user_id: json.loads(e.modules_json or "[]")
        for e in (await db.execute(select(UserExtraPermission))).scalars().all()
    }
    return [_format_user_summary(u, profiles.get(u.id), idx + 1, extras_map.get(u.id, [])) for idx, u in enumerate(users)]

@router.post("/admin/users", response_model=AdminUserSummary, status_code=status.HTTP_201_CREATED)
async def create_admin_user(
    payload: AdminUserCreateRequest,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_super_admin_session)
):
    username = payload.username.strip().lower()
    email = payload.email.strip() if payload.email and payload.email.strip() else None
    if email:
        dup_email = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
        if dup_email:
            raise HTTPException(status_code=409, detail=f"Email '{email}' is already in use.")

    role_code = normalize_role_code(payload.role)
    role_obj = (await db.execute(select(Role).where(Role.name == role_code))).scalar_one_or_none()
    if not role_obj:
        raise HTTPException(status_code=400, detail=f"Unknown role '{payload.role}'.")

    user = await create_user(
        db,
        UserCreate(
            username=username,
            password=payload.password,
            full_name=payload.full_name.strip(),
            email=email,
            role_names=[role_code],
            branch=payload.branch,
        )
    )
    if not payload.is_active:
        user.is_active = False

    profile = UserProfile(
        user_id=user.id,
        phone=payload.phone.strip() if payload.phone else None,
        staff_ref=payload.staff_ref.strip() if payload.staff_ref else None,
    )
    db.add(profile)
    await db.commit()

    extras = await set_user_extra_modules(db, user.id, payload.extra_modules) if payload.extra_modules else []
    await db.refresh(user)

    total = len(list((await db.execute(select(User.id))).scalars().all()))
    return _format_user_summary(user, profile, total, extras)

@router.patch("/admin/users/{user_id}", response_model=AdminUserSummary)
async def update_admin_user(
    user_id: uuid.UUID,
    payload: AdminUserUpdateRequest,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_super_admin_session)
):
    user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")

    if payload.full_name is not None and payload.full_name.strip():
        user.full_name = payload.full_name.strip()
    if payload.email is not None:
        new_email = payload.email.strip() or None
        if new_email and new_email != user.email:
            dup = (await db.execute(select(User).where(User.email == new_email, User.id != user.id))).scalar_one_or_none()
            if dup:
                raise HTTPException(status_code=409, detail=f"Email '{new_email}' is already in use.")
        user.email = new_email
    if payload.is_active is not None:
        user.is_active = payload.is_active
    if payload.password is not None and payload.password.strip():
        user.hashed_password = get_password_hash(payload.password.strip())

    if payload.role is not None and payload.role.strip():
        role_code = normalize_role_code(payload.role)
        role_obj = (await db.execute(select(Role).where(Role.name == role_code))).scalar_one_or_none()
        if not role_obj:
            raise HTTPException(status_code=400, detail=f"Unknown role '{payload.role}'.")
        existing_links = (await db.execute(select(UserRole).where(UserRole.user_id == user.id))).scalars().all()
        for link in existing_links:
            await db.delete(link)
        await db.flush()
        db.add(UserRole(user_id=user.id, role_id=role_obj.id))

    profile = (await db.execute(select(UserProfile).where(UserProfile.user_id == user.id))).scalar_one_or_none()
    if payload.phone is not None or payload.staff_ref is not None:
        if not profile:
            profile = UserProfile(user_id=user.id)
            db.add(profile)
        if payload.phone is not None:
            profile.phone = payload.phone.strip() or None
        if payload.staff_ref is not None:
            profile.staff_ref = payload.staff_ref.strip() or None

    await db.commit()
    if payload.extra_modules is not None:
        extras = await set_user_extra_modules(db, user.id, payload.extra_modules)
    else:
        extras = await get_user_extra_modules(db, user.id)
    await db.refresh(user)
    return _format_user_summary(user, profile, 1, extras)

@router.delete("/admin/users/{user_id}")
async def delete_admin_user(
    user_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_admin: User = Depends(require_super_admin_session)
):
    """Delete a user account cleanly when no historical operational records reference it."""
    if current_admin.id == user_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You cannot delete your own active Super Admin account."
        )

    user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")

    try:
        await db.execute(delete(UserExtraPermission).where(UserExtraPermission.user_id == user.id))
        await db.execute(delete(UserProfile).where(UserProfile.user_id == user.id))
        await db.delete(user)
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="User has historical operational records and cannot be permanently deleted. Deactivate the account instead."
        )

    return {"status": "deleted", "id": str(user_id)}

@router.get("/admin/roles-matrix")
async def list_roles_matrix(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_super_admin_session)
):
    return await get_all_role_matrices(db)

@router.put("/admin/roles-matrix/{role_key}")
async def update_roles_matrix(
    role_key: str,
    payload: RoleMatrixUpdateRequest,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_super_admin_session)
):
    saved = await save_role_matrix(db, role_key, [r.model_dump() for r in payload.matrix])
    return {"role": get_role_display_name(role_key), "matrix": saved}

@router.post("/register", response_model=UserOut)
async def register(
    data: UserCreate,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_permission("categories", "approve")) # Only manager can register users
):
    user = await create_user(db, data)
    return user

@router.get("/me", response_model=UserOut)
async def get_me(current_user: User = Depends(get_current_user)):
    return current_user

@router.post("/approvals", response_model=ApprovalRequestOut)
async def submit_approval_request(
    data: ApprovalRequestCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    req = await create_approval_request(db, data, current_user.id)
    return req

@router.post("/approvals/{request_id}/decide", response_model=ApprovalRequestOut)
async def review_approval_request(
    request_id: uuid.UUID,
    decision: ApprovalDecision,
    db: AsyncSession = Depends(get_db),
    manager: User = Depends(require_permission("products", "approve"))
):
    req = await decide_approval_request(db, request_id, decision, manager.id)
    return req

@router.get("/approvals/pending", response_model=List[ApprovalRequestOut])
async def list_pending_approvals(
    db: AsyncSession = Depends(get_db),
    manager: User = Depends(require_permission("products", "approve"))
):
    result = await db.execute(select(ApprovalRequest).where(ApprovalRequest.status == "PENDING"))
    return list(result.scalars().all())
