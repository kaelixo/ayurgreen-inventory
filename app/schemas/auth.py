import uuid
from typing import Optional, List
from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field

class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"

class UserLogin(BaseModel):
    username: str
    password: str

class PortalLoginRequest(BaseModel):
    username: str
    password: str
    remember_me: bool = False

# Backwards-compatible alias
SuperAdminLoginRequest = PortalLoginRequest

class UserCreate(BaseModel):
    username: str
    password: str
    full_name: str
    email: Optional[str] = None
    role_names: List[str] = ["INVENTORY_STAFF"]
    branch: str = "MAIN_BRANCH"

class PermissionOut(BaseModel):
    id: uuid.UUID
    resource: str
    action: str
    description: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)

class RoleOut(BaseModel):
    id: uuid.UUID
    name: str
    description: Optional[str] = None
    permissions: List[PermissionOut] = []

    model_config = ConfigDict(from_attributes=True)

class UserOut(BaseModel):
    id: uuid.UUID
    username: str
    full_name: str
    email: Optional[str] = None
    is_active: bool
    branch: str
    roles: List[RoleOut] = []

    model_config = ConfigDict(from_attributes=True)

class ApprovalRequestCreate(BaseModel):
    entity_type: str
    entity_id: uuid.UUID
    entity_version: int = 1
    reason: str

class ApprovalDecision(BaseModel):
    approved: bool
    decision_note: Optional[str] = None

class ApprovalRequestOut(BaseModel):
    id: uuid.UUID
    entity_type: str
    entity_id: uuid.UUID
    entity_version: int
    reason: str
    status: str
    requester_id: uuid.UUID
    reviewer_id: Optional[uuid.UUID] = None
    decision_note: Optional[str] = None
    created_at: datetime
    decided_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)

class PortalLoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut

# Backwards-compatible alias
SuperAdminLoginResponse = PortalLoginResponse

class AdminUserCreateRequest(BaseModel):
    username: str = Field(..., min_length=2, max_length=50)
    password: str = Field(..., min_length=4, max_length=128)
    full_name: str = Field(..., min_length=2, max_length=100)
    email: Optional[str] = None
    role: str
    is_active: bool = True
    phone: Optional[str] = None
    staff_ref: Optional[str] = None
    branch: str = "MAIN_BRANCH"
    extra_modules: List[str] = []

class AdminUserUpdateRequest(BaseModel):
    full_name: Optional[str] = None
    email: Optional[str] = None
    role: Optional[str] = None
    is_active: Optional[bool] = None
    phone: Optional[str] = None
    staff_ref: Optional[str] = None
    password: Optional[str] = None
    extra_modules: Optional[List[str]] = None

class AdminUserSummary(BaseModel):
    id: uuid.UUID
    user_code: str
    username: str
    full_name: str
    email: Optional[str] = None
    role: str
    role_code: str
    access: str
    extra_modules: List[str] = []
    status: str
    is_active: bool
    phone: Optional[str] = None
    staff_ref: Optional[str] = None
    last_activity: str

class RoleMatrixRow(BaseModel):
    module: str
    view: str
    createEdit: str
    approve: str
    export: str

class RoleMatrixUpdateRequest(BaseModel):
    matrix: List[RoleMatrixRow]
