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
