"""账号出参（Pydantic）。`password_hash` 永不出参。"""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    user_id: str
    account: str
    nickname: str | None = None
    role: str = "user"
    status: str = "active"
    created_at: datetime
    last_login_at: datetime | None = None
