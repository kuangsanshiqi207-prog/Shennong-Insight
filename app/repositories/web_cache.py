"""Web 检索缓存与每日配额的 SQLite 数据访问层。

集中 cache / quota 两张表的全部 SQL；联网检索编排留在
services/rag/search/web_search.py。
"""
from __future__ import annotations

import json
import time
from contextlib import closing

from app.integration.sqlite import connect


def reserve(path, topic, result=None, *, cache_ttl, tz_offset, daily_limit):
    """Atomic daily quota; cache only public topics and verified source links.

    返回缓存命中时返回反序列化后的 body；当日配额用尽返回 "limit"；
    正常缓存写入 / 未命中返回 None。
    """
    now = int(time.time())
    with closing(connect(path, timeout=1)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "CREATE TABLE IF NOT EXISTS cache(topic TEXT PRIMARY KEY, updated INTEGER, body TEXT)"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS quota(day INTEGER PRIMARY KEY, count INTEGER)"
        )
        if result is not None:
            db.execute(
                "INSERT OR REPLACE INTO cache VALUES(?,?,?)",
                (topic, now, json.dumps(result)),
            )
            return None
        hit = db.execute(
            "SELECT body FROM cache WHERE topic=? AND updated>?", (topic, now - cache_ttl)
        ).fetchone()
        if hit:
            return json.loads(hit[0])
        day = (now + tz_offset) // 86400
        if daily_limit == 0:
            return None
        db.execute("INSERT OR IGNORE INTO quota VALUES(?,0)", (day,))
        if not db.execute(
            "UPDATE quota SET count=count+1 WHERE day=? AND count<?", (day, daily_limit)
        ).rowcount:
            return "limit"
    return None
