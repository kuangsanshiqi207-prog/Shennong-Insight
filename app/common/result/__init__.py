"""统一响应体：Result / PageResult。

对应 Java 的 Result.java、PageResult.java。
所有接口只返回这三个字段 + request_id，前端只写一套解析。
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Generic, TypeVar

from ..error_code import ErrorCode

T = TypeVar("T")


@dataclass
class Result(Generic[T]):
    code: str = ErrorCode.OK.value
    message: str = "OK"
    data: T | None = None
    request_id: str | None = None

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
    """成功响应。"""
    return {"code": ErrorCode.OK.value, "message": "OK", "data": data, "request_id": request_id}


def fail(code: ErrorCode | str, message: str, request_id: str | None = None) -> dict:
    """失败响应：data 必须是空对象，不能是 null（接口文档 §1.4）。"""
    return {
        "code": code.value if isinstance(code, ErrorCode) else code,
        "message": message,
        "data": {},
        "request_id": request_id,
    }
