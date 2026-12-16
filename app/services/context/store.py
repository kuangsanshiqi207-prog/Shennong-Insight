"""会话上下文仓库（课程版，无 PostgreSQL）：SQLite 直连存储。

一个实例绑定一个已认证会话；识别与问答通过它共享同一份上下文。

SQL 已收口到 app/repositories/context_store.py；本文件只做编排
（异步包裹、Scope 序列化、归属/过期校验、事务边界）。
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
from app.core.config.rag import HISTORY_LIMIT
from app.core.exceptions import ContextExpired
from app.repositories import context_store as ctx_repo

from .history import Subject, SubjectGroup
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
            ctx_repo.ensure_schema(db)

    def _open(self):
        return ctx_repo.open_connection(self.path)

    async def create(self, scope: Scope):
        uid = str(uuid4())

        def insert():
            with closing(self._open()) as db, db:
                ctx_repo.insert_context(
                    db, uid, self.session_id, json.dumps(asdict(scope)), time.time() + self.ttl
                )

        await asyncio.to_thread(insert)
        return uid

    def _get(self, db, uid):
        return ctx_repo.fetch_scope(db, uid, self.session_id, time.time())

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
                ctx_repo.update_scope(db, context_id, self.session_id, json.dumps(asdict(scope)))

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
                ctx_repo.insert_history(
                    db, context_id, question, json.dumps(result, ensure_ascii=False), time.time()
                )
        await asyncio.to_thread(save)

    async def history(self, context_id):
        def fetch():
            with closing(self._open()) as db:
                if not self._get(db, context_id):
                    raise ContextExpired()
                rows = ctx_repo.fetch_history(db, context_id)
                return [{"question": q, "result": json.loads(r)} for q, r in rows]
        return await asyncio.to_thread(fetch)

    async def record_subject(self, context_id, name, *, herb_id=None):
        """把识别/选中的实体记入该 context 的对话历史（与 QA 的 advance 共用存储）。"""
        if not name or not name.strip():
            return
        await asyncio.to_thread(
            self._record_subject_sync, context_id, name.strip(), herb_id
        )

    def _record_subject_sync(self, context_id, name, herb_id):
        with closing(self._open()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if not self._get(db, context_id):
                raise ContextExpired()
            ctx_repo.ensure_session_state_schema(db)
            row = ctx_repo.fetch_session_state(db, context_id)
            if row:
                history_id, body = row
                data = json.loads(body)
            else:
                history_id, data = 0, {}
            history = [SubjectGroup.from_dict(g) for g in data.get("history", [])]
            if history and history[0].names == [name]:
                return
            history.insert(0, SubjectGroup("single", [Subject(name, herb_id)]))
            del history[HISTORY_LIMIT:]
            data["history"] = [g.to_dict() for g in history]
            # 首次识别时 body 为空，补齐 QA 侧 SessionState.restore 依赖的字段。
            data.setdefault("route", "")
            data.setdefault("observations", None)
            data.setdefault("group_active", False)
            data.setdefault("last_turn", None)
            data.setdefault("pending", None)
            ctx_repo.upsert_session_state(
                db, context_id, history_id, json.dumps(data, ensure_ascii=False)
            )
