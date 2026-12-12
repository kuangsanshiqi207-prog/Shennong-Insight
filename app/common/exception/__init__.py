"""异常体系：一个基类 + 按场景命名的子类。

对应 Java 的 BaseException 与 AccountLockedException 这类业务异常。
注意：不要用一个万能异常 + 一个 code 参数，那样调用方无法按类型捕获。
"""
from __future__ import annotations

from ..error_code import ErrorCode, http_status


class AppError(Exception):
    """所有业务异常的基类。子类只声明 code，HTTP 状态由 code 推导。"""

    code: ErrorCode = ErrorCode.INTERNAL_ERROR

    def __init__(self, message: str | None = None, *, code: ErrorCode | None = None):
        self.message = message or self.code.value
        if code is not None:
            self.code = code
        super().__init__(self.message)

    @property
    def status(self) -> int:
        return http_status(self.code)


# ---- 入参 ----
class InvalidParam(AppError):
    code = ErrorCode.INVALID_PARAM


class InvalidImage(AppError):
    code = ErrorCode.INVALID_IMAGE


class ImageTooLarge(AppError):
    code = ErrorCode.IMAGE_TOO_LARGE


# ---- 鉴权 ----
class Unauthorized(AppError):
    code = ErrorCode.UNAUTHORIZED


class AccountOrPasswordInvalid(AppError):
    code = ErrorCode.ACCOUNT_OR_PASSWORD_INVALID


class TokenRevoked(AppError):
    code = ErrorCode.TOKEN_REVOKED


class Forbidden(AppError):
    code = ErrorCode.FORBIDDEN


# ---- 资源 ----
class NotFound(AppError):
    code = ErrorCode.NOT_FOUND


class Conflict(AppError):
    code = ErrorCode.CONFLICT


class AccountExists(AppError):
    code = ErrorCode.ACCOUNT_EXISTS


class ContextExpired(AppError):
    code = ErrorCode.CONTEXT_EXPIRED


# ---- 限流 ----
class RateLimited(AppError):
    code = ErrorCode.RATE_LIMITED


class LoginLocked(AppError):
    code = ErrorCode.LOGIN_LOCKED


class RecognitionBusy(AppError):
    code = ErrorCode.RECOGNITION_BUSY


# ---- 下游 ----
class ModelNotReady(AppError):
    code = ErrorCode.MODEL_NOT_READY


class KGUnavailable(AppError):
    code = ErrorCode.KG_UNAVAILABLE


class RagUnavailable(AppError):
    code = ErrorCode.RAG_UNAVAILABLE


class RecognitionTimeout(AppError):
    code = ErrorCode.RECOGNITION_TIMEOUT


class QaTimeout(AppError):
    code = ErrorCode.QA_TIMEOUT
