"""三元库数据访问层：只做 SQL，不写业务规则。

分层位置
--------
    api        app/api/routes/user/kg_admin.py   参数校验、权限、错误映射
    services   app/services/kg/service.py        业务编排（校验策略 / 刷新索引）
    repositories（本文件）                         三元组与实体的读写
    integration app/integration/triplestore.py   连接参数（路径 / PRAGMA / 结构约定）

设计约束
--------
- 本文件不 import service，也不 import api，只依赖 integration 提供的连接与常量。
- 每个方法只做一件事：把 SQL 发出去、把行转成 dict。
- 写操作在同一个事务里追加 change_log 审计记录。
- 线程安全：连接按线程缓存（见 integration.triplestore.thread_conn）；
  写操作用进程内写锁串行化，避免 SQLITE_BUSY。

数据模型
--------
    nodes       实体（id / type / name / attrs）
    triples     三元组（subject / predicate / object / source / props）
    change_log  变更审计（action / target / before / after / actor）
"""
from __future__ import annotations

import json
import threading
from datetime import UTC, datetime
from typing import Any

from app.integration.sqlite import Connection, IntegrityError
from app.integration.triplestore import (
    EDITABLE_ATTRS,
    NODE_TYPES,
    PREDICATES,
    KGStoreError,
    connect,
)
from app.integration.triplestore import db_path as default_db_path

__all__ = ["EDITABLE_ATTRS", "NODE_TYPES", "PREDICATES", "TripleRepository"]


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class TripleRepository:
    """三元库的读写实现。"""

    def __init__(self, db_path: str | None = None) -> None:
        self.db_path = db_path or default_db_path()
        self._local = threading.local()
        self._write_lock = threading.Lock()
        self.ensure_schema()

    # ---------------- 连接 ----------------
    @property
    def conn(self) -> Connection:
        c = getattr(self._local, "conn", None)
        if c is None:
            c = connect(self.db_path)
            self._local.conn = c
        return c

    def close(self) -> None:
        c = getattr(self._local, "conn", None)
        if c is not None:
            c.close()
            self._local.conn = None

    # ---------------- 建表 ----------------
    def ensure_schema(self) -> None:
        with self.conn:
            self.conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS nodes (
                    id          TEXT PRIMARY KEY,
                    type        TEXT NOT NULL,
                    name        TEXT NOT NULL,
                    attrs       TEXT NOT NULL DEFAULT '{}',
                    created_at  TEXT NOT NULL,
                    updated_at  TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_nodes_type ON nodes(type);
                CREATE INDEX IF NOT EXISTS idx_nodes_name ON nodes(name);

                CREATE TABLE IF NOT EXISTS triples (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    subject     TEXT NOT NULL,
                    predicate   TEXT NOT NULL,
                    object      TEXT NOT NULL,
                    source      TEXT,
                    props       TEXT NOT NULL DEFAULT '{}',
                    created_at  TEXT NOT NULL,
                    updated_at  TEXT NOT NULL,
                    UNIQUE(subject, predicate, object)
                );
                CREATE INDEX IF NOT EXISTS idx_triples_sp ON triples(subject, predicate);
                CREATE INDEX IF NOT EXISTS idx_triples_po ON triples(predicate, object);
                CREATE INDEX IF NOT EXISTS idx_triples_p  ON triples(predicate);

                CREATE TABLE IF NOT EXISTS change_log (
                    id      INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts      TEXT NOT NULL,
                    action  TEXT NOT NULL,
                    target  TEXT NOT NULL,
                    before  TEXT,
                    after   TEXT,
                    actor   TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_log_ts ON change_log(ts);
                """
            )

    # ---------------- 导入 / 导出 ----------------
    def is_empty(self) -> bool:
        return self.conn.execute("SELECT COUNT(*) FROM nodes").fetchone()[0] == 0

    def import_graph(self, graph: dict, *, replace: bool = False) -> dict:
        """把 JSON 图谱写入库。replace=True 时先清空。"""
        nodes = graph.get("nodes") or {}
        edges = graph.get("edges") or []
        ts = _now()

        with self._write_lock, self.conn as c:
            if replace:
                c.execute("DELETE FROM triples")
                c.execute("DELETE FROM nodes")
                c.execute("DELETE FROM change_log")

            n_rows = 0
            for ntype in NODE_TYPES:
                for node in nodes.get(ntype, []):
                    attrs = {k: v for k, v in node.items() if k not in ("id", "name")}
                    c.execute(
                        "INSERT OR REPLACE INTO nodes"
                        "(id,type,name,attrs,created_at,updated_at) VALUES(?,?,?,?,?,?)",
                        (node["id"], ntype, node.get("name") or "",
                         json.dumps(attrs, ensure_ascii=False), ts, ts),
                    )
                    n_rows += 1

            t_rows = 0
            for e in edges:
                cur = c.execute(
                    "INSERT OR IGNORE INTO triples"
                    "(subject,predicate,object,source,props,created_at,updated_at)"
                    " VALUES(?,?,?,?,?,?,?)",
                    (e.get("from"), e.get("relation"), e.get("to"), e.get("source"),
                     json.dumps(e.get("props") or {}, ensure_ascii=False), ts, ts),
                )
                t_rows += cur.rowcount  # OR IGNORE 命中重复边时 rowcount=0，不计入

            c.execute(
                "INSERT INTO change_log(ts,action,target,before,after,actor)"
                " VALUES(?,?,?,?,?,?)",
                (ts, "IMPORT", "graph", None,
                 json.dumps({"nodes": n_rows, "triples": t_rows}, ensure_ascii=False),
                 "system"),
            )
        return {"nodes": n_rows, "triples": t_rows}

    def load_graph(self) -> dict:
        """还原成与 knowledge_graph.json 同构的字典。"""
        nodes: dict[str, list] = {t: [] for t in NODE_TYPES}
        extra: dict[str, list] = {}
        for row in self.conn.execute("SELECT id,type,name,attrs FROM nodes ORDER BY id"):
            attrs = json.loads(row["attrs"] or "{}")
            node = {"id": row["id"], "name": row["name"], **attrs}
            bucket = nodes.get(row["type"])
            if bucket is None:
                bucket = extra.setdefault(row["type"], [])
            bucket.append(node)

        edges = []
        for row in self.conn.execute(
            "SELECT subject,predicate,object,source,props FROM triples ORDER BY id"
        ):
            e = {"from": row["subject"], "to": row["object"], "relation": row["predicate"]}
            if row["source"]:
                e["source"] = row["source"]
            props = json.loads(row["props"] or "{}")
            if props:
                e["props"] = props
            edges.append(e)

        for t, rows in extra.items():
            nodes[t] = rows

        all_nodes = [n for rows in nodes.values() for n in rows]
        sources = {n.get("source") for n in all_nodes if n.get("source")}

        return {
            "meta": {
                "source": next(iter(sources), ""),
                "node_count": len(all_nodes),
                "edge_count": len(edges),
                "counts": {t: len(rows) for t, rows in nodes.items() if rows},
                "backend": "sqlite",
            },
            "nodes": nodes,
            "edges": edges,
        }

    # ---------------- 统计 ----------------
    def stats(self) -> dict:
        c = self.conn
        total_nodes = c.execute("SELECT COUNT(*) FROM nodes").fetchone()[0]
        total_triples = c.execute("SELECT COUNT(*) FROM triples").fetchone()[0]
        by_type = [
            {"type": r["type"], "count": r["n"]}
            for r in c.execute(
                "SELECT type, COUNT(*) n FROM nodes GROUP BY type ORDER BY n DESC"
            )
        ]
        by_pred = [
            {"predicate": r["predicate"], "count": r["n"]}
            for r in c.execute(
                "SELECT predicate, COUNT(*) n FROM triples GROUP BY predicate ORDER BY n DESC"
            )
        ]
        return {
            "nodes": total_nodes,
            "triples": total_triples,
            "node_types": by_type,
            "predicates": by_pred,
            "db_path": self.db_path,
        }

    # ---------------- 三元组读 ----------------
    def list_triples(
        self, *, subject: str = "", predicate: str = "", object_: str = "",
        page: int = 0, size: int = 50,
    ) -> dict:
        where, args = [], []
        if subject:
            where.append("subject = ?")
            args.append(subject)
        if predicate:
            where.append("predicate = ?")
            args.append(predicate)
        if object_:
            where.append("object = ?")
            args.append(object_)
        clause = (" WHERE " + " AND ".join(where)) if where else ""

        total = self.conn.execute(
            "SELECT COUNT(*) FROM triples" + clause, args
        ).fetchone()[0]
        rows = self.conn.execute(
            "SELECT * FROM triples" + clause + " ORDER BY id LIMIT ? OFFSET ?",
            args + [max(1, min(size, 200)), max(0, page) * max(1, size)],
        ).fetchall()

        items = []
        for r in rows:
            items.append({
                "id": r["id"],
                "subject": r["subject"],
                "predicate": r["predicate"],
                "object": r["object"],
                "subject_name": self._name(r["subject"]),
                "object_name": self._name(r["object"]),
                "source": r["source"],
                "props": json.loads(r["props"] or "{}"),
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
            })
        return {"total": total, "page": page, "size": size, "items": items}

    def _name(self, node_id: str) -> str:
        if not node_id:
            return ""
        row = self.conn.execute(
            "SELECT name FROM nodes WHERE id = ?", (node_id,)
        ).fetchone()
        return row["name"] if row else ""

    def get_triple(self, triple_id: int) -> dict | None:
        r = self.conn.execute(
            "SELECT * FROM triples WHERE id = ?", (triple_id,)
        ).fetchone()
        if not r:
            return None
        return {
            "id": r["id"], "subject": r["subject"], "predicate": r["predicate"],
            "object": r["object"], "source": r["source"],
            "props": json.loads(r["props"] or "{}"),
            "created_at": r["created_at"], "updated_at": r["updated_at"],
        }

    # ---------------- 三元组写 ----------------
    def add_triple(self, subject: str, predicate: str, object_: str,
                   source: str = "", props: dict | None = None,
                   actor: str = "") -> dict:
        self._validate_triple(subject, predicate, object_)
        ts = _now()
        with self._write_lock:
            try:
                with self.conn as c:
                    cur = c.execute(
                        "INSERT INTO triples"
                        "(subject,predicate,object,source,props,created_at,updated_at)"
                        " VALUES(?,?,?,?,?,?,?)",
                        (subject, predicate, object_, source or "",
                         json.dumps(props or {}, ensure_ascii=False), ts, ts),
                    )
                    tid = cur.lastrowid
                    self._log(c, "CREATE_TRIPLE", f"triple:{tid}", None,
                              {"subject": subject, "predicate": predicate,
                               "object": object_}, actor)
            except IntegrityError as exc:
                raise KGStoreError("该三元组已存在") from exc
        return self.get_triple(tid)

    def update_triple(self, triple_id: int, *, subject: str | None = None,
                      predicate: str | None = None, object_: str | None = None,
                      source: str | None = None, props: dict | None = None,
                      actor: str = "") -> dict:
        before = self.get_triple(triple_id)
        if not before:
            raise KGStoreError("三元组不存在")
        new = {
            "subject": subject if subject is not None else before["subject"],
            "predicate": predicate if predicate is not None else before["predicate"],
            "object": object_ if object_ is not None else before["object"],
            "source": source if source is not None else before["source"],
            "props": props if props is not None else before["props"],
        }
        self._validate_triple(new["subject"], new["predicate"], new["object"])
        ts = _now()
        with self._write_lock:
            try:
                with self.conn as c:
                    c.execute(
                        "UPDATE triples SET subject=?,predicate=?,object=?,source=?,"
                        "props=?,updated_at=? WHERE id=?",
                        (new["subject"], new["predicate"], new["object"],
                         new["source"] or "",
                         json.dumps(new["props"] or {}, ensure_ascii=False),
                         ts, triple_id),
                    )
                    self._log(c, "UPDATE_TRIPLE", f"triple:{triple_id}",
                              before, new, actor)
            except IntegrityError as exc:
                raise KGStoreError("更新后与已有三元组冲突") from exc
        return self.get_triple(triple_id)

    def delete_triple(self, triple_id: int, actor: str = "") -> bool:
        before = self.get_triple(triple_id)
        if not before:
            return False
        with self._write_lock, self.conn as c:
            c.execute("DELETE FROM triples WHERE id = ?", (triple_id,))
            self._log(c, "DELETE_TRIPLE", f"triple:{triple_id}", before, None, actor)
        return True

    def _validate_triple(self, subject: str, predicate: str, object_: str) -> None:
        if not subject or not predicate or not object_:
            raise KGStoreError("subject / predicate / object 都不能为空")
        if predicate not in PREDICATES:
            raise KGStoreError(f"不支持的谓词：{predicate}")
        for nid in (subject, object_):
            if not self.conn.execute(
                "SELECT 1 FROM nodes WHERE id=?", (nid,)
            ).fetchone():
                raise KGStoreError(f"节点不存在：{nid}")

    # ---------------- 实体 ----------------
    def list_nodes(self, *, ntype: str = "", q: str = "",
                   page: int = 0, size: int = 50) -> dict:
        where, args = [], []
        if ntype:
            where.append("type = ?")
            args.append(ntype)
        if q:
            # 植物等节点的 name 为空，真实名称在 attrs.name_zh / attrs.name_latin，
            # 一并纳入匹配，否则在页面里搜不到它们。
            where.append(
                "(name LIKE ? OR id LIKE ?"
                " OR json_extract(attrs, '$.name_zh') LIKE ?"
                " OR json_extract(attrs, '$.name_latin') LIKE ?)"
            )
            like = f"%{q}%"
            args += [like, like, like, like]
        clause = (" WHERE " + " AND ".join(where)) if where else ""
        total = self.conn.execute(
            "SELECT COUNT(*) FROM nodes" + clause, args
        ).fetchone()[0]
        rows = self.conn.execute(
            "SELECT id,type,name,updated_at FROM nodes" + clause
            + " ORDER BY type,name LIMIT ? OFFSET ?",
            args + [max(1, min(size, 200)), max(0, page) * max(1, size)],
        ).fetchall()
        return {"total": total, "page": page, "size": size,
                "items": [dict(r) for r in rows]}

    def get_node(self, node_id: str) -> dict | None:
        r = self.conn.execute(
            "SELECT * FROM nodes WHERE id = ?", (node_id,)
        ).fetchone()
        if not r:
            return None
        return {"id": r["id"], "type": r["type"], "name": r["name"],
                "attrs": json.loads(r["attrs"] or "{}"),
                "created_at": r["created_at"], "updated_at": r["updated_at"]}

    def update_node(self, node_id: str, *, name: str | None = None,
                    attrs: dict | None = None, actor: str = "") -> dict:
        before = self.get_node(node_id)
        if not before:
            raise KGStoreError("节点不存在")
        merged = dict(before["attrs"])
        if attrs:
            for k, v in attrs.items():
                if k not in EDITABLE_ATTRS:
                    raise KGStoreError(f"字段不可编辑：{k}")
                merged[k] = v
        new_name = name if name is not None else before["name"]
        ts = _now()
        with self._write_lock, self.conn as c:
            c.execute(
                "UPDATE nodes SET name=?,attrs=?,updated_at=? WHERE id=?",
                (new_name, json.dumps(merged, ensure_ascii=False), ts, node_id),
            )
            self._log(c, "UPDATE_NODE", f"node:{node_id}", before,
                      {"name": new_name, "attrs": merged}, actor)
        return self.get_node(node_id)

    def neighbors(self, node_id: str) -> dict:
        out = [
            {"id": r["id"], "predicate": r["predicate"], "direction": "out",
             "peer": r["object"], "peer_name": self._name(r["object"]),
             "source": r["source"]}
            for r in self.conn.execute(
                "SELECT id,predicate,object,source FROM triples"
                " WHERE subject=? ORDER BY predicate", (node_id,))
        ]
        inn = [
            {"id": r["id"], "predicate": r["predicate"], "direction": "in",
             "peer": r["subject"], "peer_name": self._name(r["subject"]),
             "source": r["source"]}
            for r in self.conn.execute(
                "SELECT id,predicate,subject,source FROM triples"
                " WHERE object=? ORDER BY predicate", (node_id,))
        ]
        return {"node": self.get_node(node_id), "out": out, "in": inn}

    # ---------------- 审计 ----------------
    def changelog(self, *, page: int = 0, size: int = 50) -> dict:
        total = self.conn.execute("SELECT COUNT(*) FROM change_log").fetchone()[0]
        rows = self.conn.execute(
            "SELECT * FROM change_log ORDER BY id DESC LIMIT ? OFFSET ?",
            (max(1, min(size, 200)), max(0, page) * max(1, size)),
        ).fetchall()
        items = []
        for r in rows:
            items.append({
                "id": r["id"], "ts": r["ts"], "action": r["action"],
                "target": r["target"], "actor": r["actor"],
                "before": json.loads(r["before"]) if r["before"] else None,
                "after": json.loads(r["after"]) if r["after"] else None,
            })
        return {"total": total, "page": page, "size": size, "items": items}

    def _log(self, c: Connection, action: str, target: str,
             before: Any, after: Any, actor: str) -> None:
        c.execute(
            "INSERT INTO change_log(ts,action,target,before,after,actor)"
            " VALUES(?,?,?,?,?,?)",
            (_now(), action, target,
             json.dumps(before, ensure_ascii=False) if before is not None else None,
             json.dumps(after, ensure_ascii=False) if after is not None else None,
             actor or "anonymous"),
        )
