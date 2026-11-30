import uuid
from typing import List
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.core.database import get_db
from app.core.security import create_access_token
from app.api.dependencies import get_current_user, require_permission
from app.models.auth import User, ApprovalRequest
from app.schemas.auth import (
    TokenResponse,
    UserCreate,
    UserOut,
    ApprovalRequestCreate,
    ApprovalDecision,
    ApprovalRequestOut
)
from app.services.auth_service import (
    create_user,
    authenticate_user,
    create_approval_request,
    decide_approval_request
)
from app.schemas.auth import UserLogin

router = APIRouter(prefix="/auth", tags=["Authentication & Access"])

@router.post("/login", response_model=TokenResponse)
async def login(
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: AsyncSession = Depends(get_db)
):
    creds = UserLogin(username=form_data.username, password=form_data.password)
    user = await authenticate_user(db, creds)
    access_token = create_access_token(data={"sub": user.username, "user_id": str(user.id)})
    return TokenResponse(access_token=access_token)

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
