"""统一序列化：中文不转义、时间统一 ISO8601。

对应 Java 的 JacksonConfig + JacksonObjectMapper。
FastAPI 用 Pydantic 做序列化，这里只补两件它默认不做的事：
1. ensure_ascii=False（否则中文变成 \\uXXXX，日志和响应都难读）
2. datetime / date / Decimal 的统一格式
"""
from __future__ import annotations

import json
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any

from fastapi.responses import JSONResponse

DATETIME_FORMAT = "%Y-%m-%dT%H:%M:%S%z"


def _default(obj: Any) -> Any:
    if isinstance(obj, datetime):
        return obj.strftime(DATETIME_FORMAT) if obj.tzinfo else obj.isoformat()
    if isinstance(obj, (date, time)):
        return obj.isoformat()
    if isinstance(obj, Decimal):
        return float(obj)
    if isinstance(obj, (set, frozenset)):
        return list(obj)
    raise TypeError(f"不可序列化的类型：{type(obj)!r}")


def dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, default=_default, separators=(",", ":"))


class ApiJSONResponse(JSONResponse):
    """替换默认 JSONResponse，避免中文转义。"""

    media_type = "application/json; charset=utf-8"

    def render(self, content: Any) -> bytes:
        return dumps(content).encode("utf-8")
