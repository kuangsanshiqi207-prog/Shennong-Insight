"""通用 SQLite 连接：只负责建立连接与转发 sqlite3 类型，不含任何业务约定。

三元库 / RAG 上下文 / 用户会话 / 联网检索缓存等 SQLite 使用者都从这里拿连接；
路径、超时、PRAGMA、行工厂作为参数传入，各自保留自己的结构约定。

这也是全项目唯一直接 ``import sqlite3`` 的地方——换 MySQL 时在这里旁挂一个
mysql 实现即可，业务层与 repositories 层不直接感知 sqlite3。
"""
from __future__ import annotations

import sqlite3
from typing import Any

# 原样转发 sqlite3 的类型/异常，供上层做类型注解与异常捕获，
# 这样上层代码不再需要 import sqlite3。
Connection = sqlite3.Connection
Row = sqlite3.Row
Error = sqlite3.Error
IntegrityError = sqlite3.IntegrityError


def connect(
    path: str,
    *,
    timeout: float = 5.0,
    row_factory: Any = None,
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
