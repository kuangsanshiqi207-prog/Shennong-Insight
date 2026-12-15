"""RAG 上下文与会话状态的 SQLite 数据访问层。

集中管理 rag_context / rag_history / rag_session_state 三张表的全部 SQL；
services/context 与 services/rag/dialogue 只做编排（事务、序列化、业务判断），
不写 SQL。函数按需接收已打开的 ``db`` 连接，以便在单个事务内组合。
"""
from __future__ import annotations

from typing import Any

from app.integration.sqlite import connect

SCHEMA = """
CREATE TABLE IF NOT EXISTS rag_context (
    id TEXT PRIMARY KEY, owner TEXT NOT NULL, scope TEXT NOT NULL,
    expires REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS rag_history (
    id INTEGER PRIMARY KEY, context_id TEXT NOT NULL,
    question TEXT NOT NULL, result TEXT NOT NULL, created REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS rag_history_context ON rag_history(context_id);
"""

SESSION_STATE_SCHEMA = """CREATE TABLE IF NOT EXISTS rag_session_state (
    context_id TEXT PRIMARY KEY, history_id INTEGER NOT NULL, body TEXT NOT NULL
)"""


def open_connection(path: str):
    return connect(path, timeout=1)


def ensure_schema(db) -> None:
    db.executescript(SCHEMA)


def ensure_session_state_schema(db) -> None:
    db.execute(SESSION_STATE_SCHEMA)


def fetch_scope(db, context_id: str, owner: str, now: float) -> Any:
    return db.execute(
        "SELECT scope FROM rag_context WHERE id=? AND owner=? AND expires>?",
        (context_id, owner, now),
    ).fetchone()


def insert_context(db, context_id: str, owner: str, scope_json: str, expires: float) -> None:
    db.execute(
        "INSERT INTO rag_context VALUES(?,?,?,?)",
        (context_id, owner, scope_json, expires),
    )


def update_scope(db, context_id: str, owner: str, scope_json: str) -> None:
    db.execute(
        "UPDATE rag_context SET scope=? WHERE id=? AND owner=?",
        (scope_json, context_id, owner),
    )


def insert_history(db, context_id: str, question: str, result_json: str, created: float) -> Any:
    return db.execute(
        "INSERT INTO rag_history(context_id,question,result,created) VALUES(?,?,?,?)",
        (context_id, question, result_json, created),
    )


def fetch_history(db, context_id: str):
    return db.execute(
        "SELECT question,result FROM rag_history WHERE context_id=? ORDER BY id",
        (context_id,),
    )


def stream_history(db, context_id: str):
    return db.execute(
        "SELECT id, question, result FROM rag_history WHERE context_id=? ORDER BY id",
        (context_id,),
    )


def fetch_session_state(db, context_id: str) -> Any:
    return db.execute(
        "SELECT history_id, body FROM rag_session_state WHERE context_id=?",
        (context_id,),
    ).fetchone()


def upsert_session_state(db, context_id: str, history_id: int, body_json: str) -> None:
    db.execute(
        "INSERT OR REPLACE INTO rag_session_state(context_id,history_id,body) VALUES(?,?,?)",
        (context_id, history_id, body_json),
    )
