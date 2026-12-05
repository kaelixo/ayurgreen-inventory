import uuid
from typing import Callable, Optional
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.core.database import get_db
from app.core.security import decode_access_token
from app.models.auth import User, Role, Permission

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login", auto_error=False)
SUPER_ADMIN_COOKIE_NAME = "super_admin_token"
MANAGER_COOKIE_NAME = "manager_token"

def user_has_any_role(user: User, role_names: tuple[str, ...]) -> bool:
    """Return True when the user holds at least one of the specified roles."""
    user_roles = {role.name for role in (user.roles or [])}
    return any(r in user_roles for r in role_names)

def user_has_role(user: User, role_name: str) -> bool:
    """Return True when the user holds the specified role."""
    return user_has_any_role(user, (role_name,))

async def get_portal_user_from_cookie(
    request: Request,
    db: AsyncSession,
    cookie_name: str,
    expected_scopes: tuple[str, ...],
    allowed_roles: Optional[tuple[str, ...]] = None,
) -> Optional[User]:
    """Validate a portal HttpOnly JWT cookie and return the active authorized User or None."""
    token = request.cookies.get(cookie_name)
    if not token:
        return None
    payload = decode_access_token(token)
    if not payload or payload.get("scope") not in expected_scopes or not payload.get("sub"):
        return None
    user = (await db.execute(
        select(User).where(User.username == payload["sub"])
    )).scalar_one_or_none()
    if user is None or not user.is_active:
        return None
    if allowed_roles is not None and not user_has_any_role(user, allowed_roles):
        return None
    return user

async def get_super_admin_from_cookie(request: Request, db: AsyncSession) -> Optional[User]:
    """Validate the Super Admin session cookie and return the active Super Admin user or None."""
    return await get_portal_user_from_cookie(
        request, db, SUPER_ADMIN_COOKIE_NAME, ("super_admin",), ("SUPER_ADMIN",)
    )

async def get_manager_from_cookie(request: Request, db: AsyncSession) -> Optional[User]:
    """Validate the workspace session cookie and return any active signed-in staff/manager user."""
    return await get_portal_user_from_cookie(
        request, db, MANAGER_COOKIE_NAME, ("manager", "workspace"), None
    )

async def require_super_admin_session(
    request: Request,
    db: AsyncSession = Depends(get_db)
) -> User:
    """Allow Super Admin API calls via either Super Admin HttpOnly cookie or Bearer token."""
    cookie_user = await get_super_admin_from_cookie(request, db)
    if cookie_user:
        return cookie_user

    auth_header = request.headers.get("Authorization", "")
    if auth_header.lower().startswith("bearer "):
        token = auth_header.split(" ", 1)[1].strip()
        payload = decode_access_token(token)
        if payload and payload.get("sub"):
            user = (await db.execute(
                select(User).where(User.username == payload["sub"])
            )).scalar_one_or_none()
            if user and user.is_active and user_has_role(user, "SUPER_ADMIN"):
                return user

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Super Admin authentication required."
    )

async def get_current_user(
    request: Request,
    token: Optional[str] = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_db)
) -> User:
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if token:
        payload = decode_access_token(token)
        if payload is None or "sub" not in payload:
            raise credentials_exception

        username: str = payload.get("sub")
        user = (await db.execute(
            select(User).where(User.username == username)
        )).scalar_one_or_none()
    else:
        user = await get_manager_from_cookie(request, db) or await get_super_admin_from_cookie(request, db)

    if user is None:
        raise credentials_exception
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Inactive user")
    
    return user

def require_permission(resource: str, action: str) -> Callable:
    """Dependency factory checking if current user has the required permission."""
    async def permission_checker(current_user: User = Depends(get_current_user)) -> User:
        has_perm = False
        for role in current_user.roles:
            for perm in role.permissions:
                if perm.resource == resource and perm.action == action:
                    has_perm = True
                    break
            if has_perm:
                break

        if not has_perm:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Permission denied: Requires '{action}' on '{resource}'."
            )
        return current_user

    return permission_checker
