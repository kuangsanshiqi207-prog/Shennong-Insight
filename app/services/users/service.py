"""账号服务：SQLite 直连存储（课程版无 PostgreSQL）。

与 context/store.py 同风格：每次操作自开自关连接，由路由经 run_in_threadpool 调用。
密码用 PBKDF2-HMAC-SHA256 加盐哈希（标准库，无额外依赖）。
登录失败锁定：配置 Redis（SN_REDIS_URL）时走 Redis 跨进程计数，否则降级进程内计数。

SQL 已收口到 app/repositories/user_store.py；本文件只保留业务规则。
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.core.config import settings
from app.core.constants import Message, RedisKey
from app.core.exceptions import (
    AccountExists,
    AccountOrPasswordInvalid,
    InvalidParam,
    LoginLocked,
)
from app.core.security import issue_token
from app.integration.sqlite import IntegrityError
from app.integration.redis import get_sync_redis, redis_enabled
from app.repositories.user_store import UserStore

from .protocol import UserService

_ACCOUNT_RE = re.compile(r"^[A-Za-z0-9_]{2,32}$")


def _hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, settings.pbkdf2_iterations)
    return f"{salt.hex()}${dk.hex()}"


def _verify_password(password: str, stored: str) -> bool:
    try:
        salt_hex, dk_hex = stored.split("$", 1)
    except ValueError:
        return False
    dk = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), settings.pbkdf2_iterations
    )
    return secrets.compare_digest(dk.hex(), dk_hex)


class SqliteUserService(UserService):
    def __init__(self, path: str | Path | None = None) -> None:
        path = path or (Path(settings.context_data_dir) / "users.sqlite3")
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.store = UserStore(self.path)
        self._failures: dict[str, list[float]] = {}

    # ---- 工具 ----
    @staticmethod
    def _row_to_user(row: Any) -> dict:
        return {
            "user_id": row["user_id"],
            "account": row["account"],
            "nickname": row["nickname"],
            "role": row["role"],
            "status": row["status"],
            "created_at": datetime.fromtimestamp(row["created_at"], tz=UTC),
            "last_login_at": datetime.fromtimestamp(row["last_login_at"], tz=UTC)
            if row["last_login_at"]
            else None,
        }

    def _issue(self, row: Any) -> dict:
        token, ttl = issue_token(role=row["role"], user_id=row["user_id"])
        return {"token": token, "expires_in": ttl, "user": self._row_to_user(row)}

    # ---- 登录锁定（优先 Redis 跨进程计数，不可用时降级进程内）----
    def _locked(self, account: str) -> bool:
        if redis_enabled():
            r = get_sync_redis()
            if r is not None:
                try:
                    raw = r.get(RedisKey.login_fail(account))
                    if raw is not None:
                        return int(raw) >= settings.login_fail_limit
                except Exception:
                    pass  # Redis 不可用：回退进程内
        now = time.time()
        recent = [t for t in self._failures.get(account, []) if now - t < settings.login_lock_seconds]
        self._failures[account] = recent
        return len(recent) >= settings.login_fail_limit

    def _record_failure(self, account: str) -> None:
        self._failures.setdefault(account, []).append(time.time())  # 进程内兜底始终记
        if redis_enabled():
            r = get_sync_redis()
            if r is not None:
                try:
                    key = RedisKey.login_fail(account)
                    if r.incr(key) == 1:
                        r.expire(key, settings.login_lock_seconds)
                except Exception:
                    pass

    def _clear_failures(self, account: str) -> None:
        self._failures.pop(account, None)
        if redis_enabled():
            r = get_sync_redis()
            if r is not None:
                try:
                    r.delete(RedisKey.login_fail(account))
                except Exception:
                    pass

    # ---- UserService 实现 ----
    def register(self, account: str, password: str, nickname: str | None = None) -> dict:
        account = (account or "").strip()
        if not _ACCOUNT_RE.fullmatch(account):
            raise InvalidParam("账号需 2~32 位，仅限字母/数字/下划线")
        if not 6 <= len(password) <= 64:
            raise InvalidParam("密码长度需在 6~64 位之间")
        if nickname is not None:
            nickname = nickname.strip() or None
            if len(nickname) > 20:
                raise InvalidParam("昵称最长 20 个字符")

        user_id = uuid4().hex
        try:
            self.store.insert_account(user_id, account, _hash_password(password), nickname)
        except IntegrityError as exc:
            raise AccountExists(Message.ACCOUNT_EXISTS) from exc
        row = self.store.get_by_id(user_id)
        return self._issue(row)

    def login(self, account: str, password: str) -> dict:
        account = (account or "").strip()
        if self._locked(account):
            raise LoginLocked(Message.LOGIN_LOCKED)
        row = self.store.get_by_account(account)
        if row is None or row["status"] != "active" or not _verify_password(password, row["password_hash"]):
            self._record_failure(account)
            raise AccountOrPasswordInvalid(Message.ACCOUNT_OR_PASSWORD_INVALID)
        self._clear_failures(account)
        self.store.update_last_login(row["user_id"])
        row = self.store.get_by_id(row["user_id"])
        return self._issue(row)

    def profile(self, user_id: str) -> dict | None:
        row = self.store.get_by_id(user_id)
        return self._row_to_user(row) if row else None

    def add_history(self, user_id: str, item: dict) -> None:
        self.store.insert_history(user_id, item)

    def history(self, user_id: str, limit: int = 20) -> list[dict]:
        limit = max(1, min(int(limit), 50))
        return [json.loads(item) for item in self.store.list_history(user_id, limit)]


_service: SqliteUserService | None = None


def get_user_service() -> SqliteUserService:
    """进程内单例（SQLite 文件只建一次表）。"""
    global _service
    if _service is None:
        _service = SqliteUserService()
    return _service
