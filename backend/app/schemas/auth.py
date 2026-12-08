from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import EmailStr, Field

from app.db.models.enums import Role
from app.schemas.common import AttestModel


class RegisterRequest(AttestModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=200)
    org_name: str = Field(min_length=1, max_length=200)


class LoginRequest(AttestModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)


class RefreshRequest(AttestModel):
    refresh_token: str


class UserOut(AttestModel):
    id: uuid.UUID
    email: str
    role: Role
    is_active: bool
    org_id: uuid.UUID
    created_at: datetime


class OrganizationOut(AttestModel):
    id: uuid.UUID
    name: str
    created_at: datetime


class TokenPair(AttestModel):
    user: UserOut
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int


class AccessToken(AttestModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


class MeOut(AttestModel):
    user: UserOut
    organization: OrganizationOut
