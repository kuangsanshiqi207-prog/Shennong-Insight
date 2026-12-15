"""QA-only SQLite adapter, sharing ownership and expiry checks with recognition.

SQL 已收口到 app/repositories/context_store.py；本文件只做编排：
把快照迁移、历史流式重建、原子写入组合进单事务。
"""

import json
import time
from contextlib import closing
from dataclasses import asdict

from app.core.exceptions import ContextExpired
from app.repositories import context_store as ctx_repo
from app.services.context.scope import Scope

from ..understanding.comparison import comparison
from .memory import SessionState


def _open_state(db, contexts, uid, coordinator=None):
    row = ctx_repo.fetch_scope(db, uid, contexts.session_id, time.time())
    if not row:
        raise ContextExpired()
    scope = json.loads(row[0])
    scope["entries"] = tuple(scope["entries"])
    snapshot = ctx_repo.fetch_session_state(db, uid)
    if snapshot:
        revision, body = snapshot
        return Scope(**scope), SessionState.restore(json.loads(body)), revision
    # First access to a pre-migration session. Stream rows instead of materializing all answers.
    memory, revision = SessionState(), 0
    for row_id, question, result in ctx_repo.stream_history(db, uid):
        revision = row_id
        data = json.loads(result)
        if (
            coordinator
            and data.get("matches")
            and not data.get("_subjects")
            and data.get("route") != "TEXT_ID"
        ):
            parsed = comparison(data.get("_resolved_question") or question, coordinator)
            if parsed and [item.name for item in parsed[0]] == data["matches"]:
                data["_comparison_tail"] = parsed[1]
                data["_subjects"] = {item.name: item.herb_id for item in parsed[0]}
        memory.advance(question, data)
    return Scope(**scope), memory, revision


def load_state(contexts, uid, coordinator=None):
    with closing(contexts._open()) as db, db:
        ctx_repo.ensure_session_state_schema(db)
        db.execute("BEGIN")
        return _open_state(db, contexts, uid, coordinator)


def commit_turn(contexts, uid, question, result, target, memory, revision):
    """Atomically append the original turn, advance the snapshot and sync shared scope."""
    with closing(contexts._open()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if not ctx_repo.fetch_scope(db, uid, contexts.session_id, time.time()):
            raise ContextExpired()
        ctx_repo.ensure_session_state_schema(db)
        latest = ctx_repo.fetch_session_state(db, uid)
        if latest and latest[0] != revision:
            # A concurrently completed turn must not disappear from the entity history.
            _, memory, _ = _open_state(db, contexts, uid)
        memory.advance(question, result)
        cursor = ctx_repo.insert_history(
            db, uid, question, json.dumps(result, ensure_ascii=False), time.time()
        )
        ctx_repo.upsert_session_state(
            db, uid, cursor.lastrowid, json.dumps(memory.dump(), ensure_ascii=False)
        )
        if target is not None:
            ctx_repo.update_scope(db, uid, contexts.session_id, json.dumps(asdict(target)))
