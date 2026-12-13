"""账号服务：SQLite 直连存储（课程版无 PostgreSQL）。

与 context/store.py 同风格：每次操作自开自关连接，由路由经 run_in_threadpool 调用。
密码用 PBKDF2-HMAC-SHA256 加盐哈希（标准库，无额外依赖）。
登录失败锁定：配置 Redis（SN_REDIS_URL）时走 Redis 跨进程计数，否则降级进程内计数。
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import sqlite3
import time
from contextlib import closing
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
from app.integration.redis import get_sync_redis, redis_enabled
from app.integration.sqlite import connect

from .protocol import UserService

#: PBKDF2 迭代次数（课程版够用；生产可提到 60 万）
_PBKDF2_ITERATIONS = 120_000

_ACCOUNT_RE = re.compile(r"^[A-Za-z0-9_]{2,32}$")


def _hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PBKDF2_ITERATIONS)
    return f"{salt.hex()}${dk.hex()}"


def _verify_password(password: str, stored: str) -> bool:
    try:
        salt_hex, dk_hex = stored.split("$", 1)
    except ValueError:
        return False
    dk = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), _PBKDF2_ITERATIONS
    )
    return secrets.compare_digest(dk.hex(), dk_hex)


class SqliteUserService(UserService):
    def __init__(self, path: str | Path | None = None) -> None:
        path = path or (Path(settings.context_data_dir) / "users.sqlite3")
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with closing(self._open()) as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS account (
                    user_id TEXT PRIMARY KEY,
                    account TEXT NOT NULL UNIQUE,
                    password_hash TEXT NOT NULL,
                    nickname TEXT,
                    role TEXT NOT NULL DEFAULT 'user',
                    status TEXT NOT NULL DEFAULT 'active',
                    created_at REAL NOT NULL,
                    last_login_at REAL
                );
                CREATE TABLE IF NOT EXISTS user_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL,
                    item TEXT NOT NULL,
                    created REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS user_history_user ON user_history(user_id, id);
                """
            )
        self._failures: dict[str, list[float]] = {}

    def _open(self) -> sqlite3.Connection:
        return connect(self.path, timeout=5)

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

    def _get_by_account(self, account: str) -> Any:
        with closing(self._open()) as db:
            db.row_factory = sqlite3.Row
            return db.execute("SELECT * FROM account WHERE account = ?", (account,)).fetchone()

    def _get_by_id(self, user_id: str) -> Any:
        with closing(self._open()) as db:
            db.row_factory = sqlite3.Row
            return db.execute("SELECT * FROM account WHERE user_id = ?", (user_id,)).fetchone()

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
        now = time.time()
        with closing(self._open()) as db, db:
            try:
                db.execute(
                    "INSERT INTO account(user_id, account, password_hash, nickname, role, status, created_at) "
                    "VALUES(?,?,?,?,?,?,?)",
                    (user_id, account, _hash_password(password), nickname, "user", "active", now),
                )
            except sqlite3.IntegrityError as exc:
                raise AccountExists(Message.ACCOUNT_EXISTS) from exc
        row = self._get_by_id(user_id)
        return self._issue(row)

    def login(self, account: str, password: str) -> dict:
        account = (account or "").strip()
        if self._locked(account):
            raise LoginLocked(Message.LOGIN_LOCKED)
        row = self._get_by_account(account)
        if row is None or row["status"] != "active" or not _verify_password(password, row["password_hash"]):
            self._record_failure(account)
            raise AccountOrPasswordInvalid(Message.ACCOUNT_OR_PASSWORD_INVALID)
        self._clear_failures(account)
        with closing(self._open()) as db, db:
            db.execute("UPDATE account SET last_login_at = ? WHERE user_id = ?", (time.time(), row["user_id"]))
        row = self._get_by_id(row["user_id"])
        return self._issue(row)

    def profile(self, user_id: str) -> dict | None:
        row = self._get_by_id(user_id)
        return self._row_to_user(row) if row else None

    def add_history(self, user_id: str, item: dict) -> None:
        with closing(self._open()) as db, db:
            db.execute(
                "INSERT INTO user_history(user_id, item, created) VALUES(?,?,?)",
                (user_id, json.dumps(item, ensure_ascii=False), time.time()),
            )

    def history(self, user_id: str, limit: int = 20) -> list[dict]:
        limit = max(1, min(int(limit), 50))
        with closing(self._open()) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute(
                "SELECT item FROM user_history WHERE user_id = ? ORDER BY id DESC LIMIT ?",
                (user_id, limit),
            ).fetchall()
        return [json.loads(r["item"]) for r in rows]


_service: SqliteUserService | None = None


def get_user_service() -> SqliteUserService:
    """进程内单例（SQLite 文件只建一次表）。"""
    global _service
    if _service is None:
        _service = SqliteUserService()
    return _service
