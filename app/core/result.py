"""统一响应体：Result / PageResult。

对外字段与《接口设计说明书》§1.4 一致：数字 code + error 枚举（失败时）+
message + data + request_id + timestamp。
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Generic, TypeVar

from .enums import CODE, ErrorCode

T = TypeVar("T")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class Result(Generic[T]):
    code: int = CODE[ErrorCode.OK]
    message: str = "OK"
    data: T | None = None
    error: str | None = None
    request_id: str | None = None
    timestamp: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class PageResult(Generic[T]):
    items: list[T] = field(default_factory=list)
    total: int = 0
    page: int = 1
    size: int = 20
    next_cursor: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def ok(data: Any = None, request_id: str | None = None) -> dict:
    """成功响应：无 error 字段（接口设计 §1.4）。"""
    return {
        "code": CODE[ErrorCode.OK],
        "message": "OK",
        "data": data,
        "request_id": request_id,
        "timestamp": _now(),
    }


def fail(code: ErrorCode, message: str, request_id: str | None = None) -> dict:
    """失败响应：data 为空对象（非 null），带 error 枚举。"""
    return {
        "code": CODE[code],
        "message": message,
        "error": code.value,
        "data": {},
        "request_id": request_id,
        "timestamp": _now(),
    }
