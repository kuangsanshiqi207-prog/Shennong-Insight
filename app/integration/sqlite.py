"""通用 SQLite 连接：只负责建立连接，不含任何业务约定。

三元库 / RAG 上下文 / 用户会话三个 SQLite 使用者都从这里拿连接；
路径、超时、PRAGMA、行工厂作为参数传入，各自保留自己的结构约定。
"""
from __future__ import annotations

import sqlite3


def connect(
    path: str,
    *,
    timeout: float = 5.0,
    row_factory=None,
    check_same_thread: bool = True,
    pragmas: tuple[str, ...] = (),
) -> sqlite3.Connection:
    """建立一条 SQLite 连接。

    - timeout            忙等待秒数
    - row_factory        sqlite3.Row 等，按需传入
    - check_same_thread  跨线程复用时传 False
    - pragmas            连接建立后立即执行的 PRAGMA
    """
    conn = sqlite3.connect(path, timeout=timeout, check_same_thread=check_same_thread)
    if row_factory is not None:
        conn.row_factory = row_factory
    for pragma in pragmas:
        conn.execute(pragma)
    return conn
