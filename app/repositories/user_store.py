"""用户账号与浏览历史的 SQLite 数据访问层。

集中管理 account / user_history 两张表的全部 SQL；账号服务的业务规则
（密码哈希、登录锁定、令牌签发）留在 services/users/service.py。
"""
from __future__ import annotations

import json
import time
from contextlib import closing
from typing import Any

from app.integration.sqlite import Row, connect

SCHEMA = """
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


class UserStore:
    def __init__(self, path: str) -> None:
        self.path = path
        with closing(self._open()) as db:
            db.executescript(SCHEMA)

    def _open(self):
        return connect(self.path, timeout=5)

    def get_by_account(self, account: str) -> Any:
        with closing(self._open()) as db:
            db.row_factory = Row
            return db.execute(
                "SELECT * FROM account WHERE account = ?", (account,)
            ).fetchone()

    def get_by_id(self, user_id: str) -> Any:
        with closing(self._open()) as db:
            db.row_factory = Row
            return db.execute(
                "SELECT * FROM account WHERE user_id = ?", (user_id,)
            ).fetchone()

    def insert_account(
        self, user_id: str, account: str, password_hash: str, nickname: str | None
    ) -> None:
        with closing(self._open()) as db, db:
            db.execute(
                "INSERT INTO account(user_id, account, password_hash, nickname, role, status, created_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (user_id, account, password_hash, nickname, "user", "active", time.time()),
            )

    def update_last_login(self, user_id: str) -> None:
        with closing(self._open()) as db, db:
            db.execute(
                "UPDATE account SET last_login_at = ? WHERE user_id = ?",
                (time.time(), user_id),
            )

    def insert_history(self, user_id: str, item: dict) -> None:
        with closing(self._open()) as db, db:
            db.execute(
                "INSERT INTO user_history(user_id, item, created) VALUES(?,?,?)",
                (user_id, json.dumps(item, ensure_ascii=False), time.time()),
            )

    def list_history(self, user_id: str, limit: int) -> list[str]:
        with closing(self._open()) as db:
            db.row_factory = Row
            rows = db.execute(
                "SELECT item FROM user_history WHERE user_id = ? ORDER BY id DESC LIMIT ?",
                (user_id, limit),
            ).fetchall()
        return [r["item"] for r in rows]
