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

from app.integration.sqlite import connect as _sqlite_connect

# ---------------- 连接参数 ----------------

#: 默认库路径：app/services/kg/data/kg.db
DEFAULT_DB_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "services", "kg", "data", "kg.db",
)

#: 忙等待超时（秒）：写锁竞争时最多等这么久
DEFAULT_TIMEOUT = 15.0

#: 连接建立后立即执行的 PRAGMA
#: - journal_mode=WAL：读写并发，写不阻塞读
#: - foreign_keys=ON：为将来的外键约束预留
#: - synchronous=NORMAL：WAL 下的推荐值，兼顾安全与速度
PRAGMAS = (
    "PRAGMA journal_mode=WAL",
    "PRAGMA foreign_keys=ON",
    "PRAGMA synchronous=NORMAL",
)


# ---------------- 结构约定 ----------------

#: 允许的谓词（三元组的 predicate 取值域）
PREDICATES = (
    "TREATS",              # 药材/方剂 -> 症状
    "HAS_EFFICACY",        # 药材/方剂 -> 功效
    "CONTAINS",            # 方剂 -> 药材
    "FROM_PLANT",          # 药材 -> 植物
    "HAS_PART",            # 药材 -> 部位
    "HARVEST_SEASON",      # 药材 -> 产季
    "INCOMPATIBLE_WITH",   # 药材 -> 药材（十八反/十九畏）
    "SAME_ORIGIN",         # 药材 -> 药材（同源）
    "CONFUSABLE_WITH",     # 药材 -> 药材（易混）
)

#: 实体类型（节点的 type 取值域）
NODE_TYPES = ("herb", "formula", "symptom", "efficacy", "plant", "part", "season")

#: 节点属性里允许被编辑的字段（防止误改 id / type）
EDITABLE_ATTRS = (
    "name", "latin", "aliases", "part", "plant_latin", "toxic", "toxicity",
    "origin_plant", "nature", "meridians", "efficacy", "indications",
    "processing", "storage", "identification", "contraindications",
    "harvest", "source", "no",
)


class KGStoreError(Exception):
    """三元库接入层错误（供 service / 路由映射成 4xx）。

    三元库初始化失败时，service 用它表达"三元库不可用，已回退 JSON"。
    """


# ---------------- 连接 ----------------

_local = threading.local()


def db_path() -> str:
    """三元库文件路径，可用环境变量 SN_KG_DB 覆盖。"""
    return os.environ.get("SN_KG_DB") or DEFAULT_DB_PATH


def timeout_seconds() -> float:
    """忙等待超时秒数，可用环境变量 SN_KG_TIMEOUT 覆盖。"""
    raw = os.environ.get("SN_KG_TIMEOUT")
    if not raw:
        return DEFAULT_TIMEOUT
    try:
        return float(raw)
    except ValueError:
        return DEFAULT_TIMEOUT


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
