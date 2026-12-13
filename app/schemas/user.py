"""账号出入参（Pydantic）。`password_hash` 永不出参。"""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    user_id: str
    account: str
    nickname: str | None = None
    role: str = "user"
    status: str = "active"
    created_at: datetime
    last_login_at: datetime | None = None


class RegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account: str = Field(min_length=2, max_length=32, pattern=r"^[A-Za-z0-9_]+$")
    password: str = Field(min_length=6, max_length=64)
    nickname: str | None = Field(default=None, max_length=20)


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account: str = Field(min_length=1, max_length=32)
    password: str = Field(min_length=1, max_length=64)


class AuthData(BaseModel):
    token: str
    expires_in: int
    user: UserRead


class AuthResponse(BaseModel):
    code: int
    message: str
    data: AuthData
    request_id: str | None = None
    timestamp: str


class ProfileResponse(BaseModel):
    code: int
    message: str
    data: UserRead
    request_id: str | None = None
    timestamp: str


class AuthError(BaseModel):
    code: int
    message: str
    error: str
    data: dict
    request_id: str | None = None
    timestamp: str
