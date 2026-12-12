"""错误码枚举：ErrorCode 与《接口设计说明书》§1.5 一一对应。

`ErrorCode` 的 value 是对外 `error` 枚举（字符串）；对外数字 `code` 见 `CODE`；
HTTP 状态见 `HTTP_STATUS`。新增错误码时同步更新接口文档；
中文文案去 constants.Message。
"""
from __future__ import annotations

from enum import Enum


class ErrorCode(str, Enum):
    OK = "OK"

    # 400 / 413 / 422 入参
    INVALID_IMAGE = "INVALID_IMAGE"
    UNSUPPORTED_FORMAT = "UNSUPPORTED_FORMAT"
    IMAGE_TOO_LARGE = "IMAGE_TOO_LARGE"
    INVALID_PARAM = "INVALID_PARAM"

    # 401 / 403 鉴权
    UNAUTHORIZED = "UNAUTHORIZED"
    ACCOUNT_OR_PASSWORD_INVALID = "ACCOUNT_OR_PASSWORD_INVALID"
    TOKEN_REVOKED = "TOKEN_REVOKED"
    FORBIDDEN = "FORBIDDEN"

    # 404 / 409 资源
    NOT_FOUND = "NOT_FOUND"
    ACCOUNT_EXISTS = "ACCOUNT_EXISTS"
    CONTEXT_EXPIRED = "CONTEXT_EXPIRED"

    # 429 限流
    RATE_LIMITED = "RATE_LIMITED"
    LOGIN_LOCKED = "LOGIN_LOCKED"
    RECOGNIZE_BUSY = "RECOGNIZE_BUSY"

    # 5xx
    INTERNAL_ERROR = "INTERNAL_ERROR"
    MODEL_NOT_READY = "MODEL_NOT_READY"
    MODEL_UNAVAILABLE = "MODEL_UNAVAILABLE"
    KG_UNAVAILABLE = "KG_UNAVAILABLE"
    RAG_UNAVAILABLE = "RAG_UNAVAILABLE"
    RECOGNIZE_TIMEOUT = "RECOGNIZE_TIMEOUT"
    QA_TIMEOUT = "QA_TIMEOUT"


#: 对外数字 code，与 error 枚举一一对应（接口设计 §1.5；未列出的按 500 兜底）
CODE: dict[ErrorCode, int] = {
    ErrorCode.OK: 0,
    ErrorCode.INVALID_IMAGE: 40010,
    ErrorCode.UNSUPPORTED_FORMAT: 40012,
    ErrorCode.IMAGE_TOO_LARGE: 40011,
    ErrorCode.INVALID_PARAM: 42210,
    ErrorCode.UNAUTHORIZED: 40100,
    ErrorCode.ACCOUNT_OR_PASSWORD_INVALID: 40101,
    ErrorCode.TOKEN_REVOKED: 40102,
    ErrorCode.FORBIDDEN: 40300,
    ErrorCode.NOT_FOUND: 40400,
    ErrorCode.ACCOUNT_EXISTS: 40901,
    ErrorCode.CONTEXT_EXPIRED: 40900,
    ErrorCode.RATE_LIMITED: 42900,
    ErrorCode.LOGIN_LOCKED: 42901,
    ErrorCode.RECOGNIZE_BUSY: 42902,
    ErrorCode.INTERNAL_ERROR: 50000,
    ErrorCode.MODEL_NOT_READY: 50303,
    ErrorCode.MODEL_UNAVAILABLE: 50300,
    ErrorCode.KG_UNAVAILABLE: 50301,
    ErrorCode.RAG_UNAVAILABLE: 50302,
    ErrorCode.RECOGNIZE_TIMEOUT: 50400,
    ErrorCode.QA_TIMEOUT: 50401,
}


#: 错误码 → HTTP 状态。未列出的按 500 处理。
HTTP_STATUS: dict[ErrorCode, int] = {
    ErrorCode.OK: 200,
    ErrorCode.INVALID_IMAGE: 400,
    ErrorCode.UNSUPPORTED_FORMAT: 400,
    ErrorCode.IMAGE_TOO_LARGE: 413,
    ErrorCode.INVALID_PARAM: 422,
    ErrorCode.UNAUTHORIZED: 401,
    ErrorCode.ACCOUNT_OR_PASSWORD_INVALID: 401,
    ErrorCode.TOKEN_REVOKED: 401,
    ErrorCode.FORBIDDEN: 403,
    ErrorCode.NOT_FOUND: 404,
    ErrorCode.ACCOUNT_EXISTS: 409,
    ErrorCode.CONTEXT_EXPIRED: 409,
    ErrorCode.RATE_LIMITED: 429,
    ErrorCode.LOGIN_LOCKED: 429,
    ErrorCode.RECOGNIZE_BUSY: 429,
    ErrorCode.INTERNAL_ERROR: 500,
    ErrorCode.MODEL_NOT_READY: 503,
    ErrorCode.MODEL_UNAVAILABLE: 503,
    ErrorCode.KG_UNAVAILABLE: 503,
    ErrorCode.RAG_UNAVAILABLE: 503,
    ErrorCode.RECOGNIZE_TIMEOUT: 504,
    ErrorCode.QA_TIMEOUT: 504,
}


def http_status(code: ErrorCode) -> int:
    return HTTP_STATUS.get(code, 500)
