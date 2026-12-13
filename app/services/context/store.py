"""会话上下文仓库（课程版，无 PostgreSQL）：SQLite 直连存储。

一个实例绑定一个已认证会话；识别与问答通过它共享同一份上下文。
"""
from __future__ import annotations

import asyncio
import json
import time
from contextlib import closing
from dataclasses import asdict
from typing import Protocol
from uuid import uuid4

from app.core.config import settings
from app.core.exceptions import ContextExpired
from app.integration.sqlite import connect

from .scope import Scope


class ContextStore(Protocol):
    """Resolve within the authenticated session only. Expired/foreign IDs return None."""
    async def resolve(self, context_id: str) -> Scope | None: ...
    async def record(self, context_id: str, question: str, result: dict) -> None: ...


class LocalContexts:
    def __init__(self, path, session_id, *, ttl=settings.context_ttl_seconds):
        if not session_id or not session_id.strip():
            raise ValueError("Missing session")
        self.path, self.session_id, self.ttl = path, session_id, ttl
        with closing(self._open()) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS rag_context (
                    id TEXT PRIMARY KEY, owner TEXT NOT NULL, scope TEXT NOT NULL,
                    expires REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS rag_history (
                    id INTEGER PRIMARY KEY, context_id TEXT NOT NULL,
                    question TEXT NOT NULL, result TEXT NOT NULL, created REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS rag_history_context ON rag_history(context_id);
            """)

    def _open(self):
        return connect(self.path, timeout=1)

    async def create(self, scope: Scope):
        uid = str(uuid4())

        def insert():
            with closing(self._open()) as db, db:
                db.execute("INSERT INTO rag_context VALUES(?,?,?,?)",
                           (uid, self.session_id, json.dumps(asdict(scope)), time.time()+self.ttl))

        await asyncio.to_thread(insert)
        return uid

    def _get(self, db, uid):
        return db.execute("SELECT scope FROM rag_context WHERE id=? AND owner=? AND expires>?",
                          (uid, self.session_id, time.time())).fetchone()

    async def update_scope(self, context_id, scope):
        """本轮解析到的实体与建上下文时的实体不同时，把“当前药材”滚动更新到新药。

        这样同一对话里先问甘草、再问黄连，下一句“它的别名呢”指黄连，
        且不需要新开对话。归属/过期校验与 resolve 一致，不匹配则抛 ContextExpired。
        """
        def save():
            with closing(self._open()) as db, db:
                db.execute("BEGIN IMMEDIATE")
                if not self._get(db, context_id):
                    raise ContextExpired()
                db.execute("UPDATE rag_context SET scope=? WHERE id=? AND owner=?",
                           (json.dumps(asdict(scope)), context_id, self.session_id))
        await asyncio.to_thread(save)

    async def resolve(self, context_id):
        def load():
            with closing(self._open()) as db:
                row = self._get(db, context_id)
                if not row:
                    return None
                data = json.loads(row[0])
                data["entries"] = tuple(data["entries"])
                return Scope(**data)
        return await asyncio.to_thread(load)

    async def record(self, context_id, question, result):
        def save():
            with closing(self._open()) as db, db:
                db.execute("BEGIN IMMEDIATE")
                if not self._get(db, context_id):
                    raise ContextExpired()
                db.execute("INSERT INTO rag_history(context_id,question,result,created) VALUES(?,?,?,?)",
                           (context_id, question, json.dumps(result, ensure_ascii=False), time.time()))
        await asyncio.to_thread(save)

    async def history(self, context_id):
        def fetch():
            with closing(self._open()) as db:
                if not self._get(db, context_id):
                    raise ContextExpired()
                rows = db.execute("SELECT question,result FROM rag_history WHERE context_id=? ORDER BY id",
                                  (context_id,))
                return [{"question": q, "result": json.loads(r)} for q, r in rows]
        return await asyncio.to_thread(fetch)
