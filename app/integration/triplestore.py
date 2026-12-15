"""知识图谱三元库（SQLite）接入定义：连接参数 + 结构约定。

与 redis.py / llm.py 同理：三元库是外部存储，FastAPI 不管，这里是胶水。

本文件只放**接入相关**内容：
    1. 连接参数（路径 / 超时 / PRAGMA / 线程本地连接）
    2. 三元库的结构约定（节点类型、谓词、可编辑字段、异常）

**不含任何 SQL 与增删改查**——数据访问层在 `app/repositories/triple.py`。

为什么放 integration：
    项目里所有"外部系统客户端"都在这里（Redis / LLM / 未来的 Neo4j / OSS）。
    三元库虽然不是网络服务，但同样是进程外持久化，归到这里语义一致。

连接本身委托给 app/integration/sqlite.py（通用连接），这里只补充三元库的
路径 / 超时 / PRAGMA / 行工厂等约定。

连接参数
--------
    SN_KG_DB      三元库文件路径（默认 app/services/kg/data/kg.db）
    SN_KG_TIMEOUT 忙等待超时秒数（默认 15）

线程模型
--------
    SQLite 连接不能跨线程共享，所以按线程缓存一个连接；
    WAL 模式让"一写多读"可以并发。
"""
from __future__ import annotations

import os
import sqlite3
import threading

from app.core.config import settings
from app.core.config.kg import (
    DEFAULT_DB_PATH,
    DEFAULT_TIMEOUT,
    EDITABLE_ATTRS,
    NODE_TYPES,
    PRAGMAS,
    PREDICATES,
)
from app.integration.sqlite import connect as _sqlite_connect

# ---------------- 连接参数 ----------------
# 路径 / 超时 / PRAGMA 与结构约定（谓词、节点类型、可编辑字段）统一在
# app.core.config.kg 定义，这里仅转发以保持历史导入路径不变。


class KGStoreError(Exception):
    """三元库接入层错误（供 service / 路由映射成 4xx）。

    三元库初始化失败时，service 用它表达"三元库不可用，已回退 JSON"。
    """


# ---------------- 连接 ----------------

_local = threading.local()


def db_path() -> str:
    """三元库文件路径，可用环境变量 SN_KG_DB 覆盖。"""
    return settings.kg_db_path


def timeout_seconds() -> float:
    """忙等待超时秒数，可用环境变量 SN_KG_TIMEOUT 覆盖。"""
    return settings.kg_timeout_s


def is_available(path: str | None = None) -> bool:
    """三元库文件是否已存在（未迁移时返回 False，调用方据此回退 JSON）。"""
    return os.path.exists(path or db_path())


def connect(path: str | None = None) -> sqlite3.Connection:
    """建立一条新连接并应用 PRAGMA（不做缓存）。"""
    target = path or db_path()
    parent = os.path.dirname(os.path.abspath(target))
    if parent:
        os.makedirs(parent, exist_ok=True)
    return _sqlite_connect(
        target,
        timeout=timeout_seconds(),
        row_factory=sqlite3.Row,
        check_same_thread=False,
        pragmas=PRAGMAS,
    )


def thread_conn(path: str | None = None) -> sqlite3.Connection:
    """当前线程的连接（首次调用时建立并缓存）。"""
    conn = getattr(_local, "conn", None)
    if conn is None:
        conn = connect(path)
        _local.conn = conn
    return conn


def reset() -> None:
    """关闭并丢弃当前线程的连接（测试 / 热重载用）。"""
    conn = getattr(_local, "conn", None)
    if conn is not None:
        conn.close()
        _local.conn = None
