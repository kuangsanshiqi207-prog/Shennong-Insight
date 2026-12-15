"""QA-only SQLite adapter, sharing ownership and expiry checks with recognition."""

import json
import time
from contextlib import closing
from dataclasses import asdict

from app.core.exceptions import ContextExpired
from app.services.context.scope import Scope

from ..understanding.comparison import comparison
from .memory import SessionState

_SCHEMA = """CREATE TABLE IF NOT EXISTS rag_session_state (
    context_id TEXT PRIMARY KEY, history_id INTEGER NOT NULL, body TEXT NOT NULL
)"""


def _open_state(db, contexts, uid, coordinator=None):
    row = contexts._get(db, uid)
    if not row:
        raise ContextExpired()
    scope = json.loads(row[0])
    scope["entries"] = tuple(scope["entries"])
    snapshot = db.execute(
        "SELECT history_id, body FROM rag_session_state WHERE context_id=?", (uid,)
    ).fetchone()
    if snapshot:
        revision, body = snapshot
        return Scope(**scope), SessionState.restore(json.loads(body)), revision
    # First access to a pre-migration session. Stream rows instead of materializing all answers.
    memory, revision = SessionState(), 0
    for row_id, question, result in db.execute(
        "SELECT id, question, result FROM rag_history WHERE context_id=? ORDER BY id",
        (uid,),
    ):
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
        db.execute(_SCHEMA)
        db.execute("BEGIN")
        return _open_state(db, contexts, uid, coordinator)


def commit_turn(contexts, uid, question, result, target, memory, revision):
    """Atomically append the original turn, advance the snapshot and sync shared scope."""
    with closing(contexts._open()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if not contexts._get(db, uid):
            raise ContextExpired()
        db.execute(_SCHEMA)
        latest = db.execute(
            "SELECT history_id FROM rag_session_state WHERE context_id=?", (uid,)
        ).fetchone()
        if latest and latest[0] != revision:
            # A concurrently completed turn must not disappear from the entity history.
            _, memory, _ = _open_state(db, contexts, uid)
        memory.advance(question, result)
        cursor = db.execute(
            "INSERT INTO rag_history(context_id,question,result,created) VALUES(?,?,?,?)",
            (uid, question, json.dumps(result, ensure_ascii=False), time.time()),
        )
        db.execute(
            "INSERT OR REPLACE INTO rag_session_state(context_id,history_id,body) VALUES(?,?,?)",
            (uid, cursor.lastrowid, json.dumps(memory.dump(), ensure_ascii=False)),
        )
        if target is not None:
            db.execute(
                "UPDATE rag_context SET scope=? WHERE id=? AND owner=?",
                (json.dumps(asdict(target)), uid, contexts.session_id),
            )
