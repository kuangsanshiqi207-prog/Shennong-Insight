"""跨模块共享常量：Redis key 模板、JWT claims 键、对外提示文案。

只放"两个以上模块都要用"的东西。业务常量（药材状态、识别 reason 枚举等）
留在各自 service 或 core/enums.py 里，不要往这里塞。
"""
from __future__ import annotations


class RedisKey:
    """Redis key 模板统一在这里，避免各模块自己拼字符串。"""

    CONTEXT = "ctx:{context_id}"
    LOGIN_FAIL = "login:fail:{account}"
    JWT_BLACKLIST = "jwt:blacklist:{jti}"
    RATE_LIMIT = "rate:{scope}:{key}"
    RECOGNIZE_IDEMPOTENT = "rec:idem:{image_hash}"

    @classmethod
    def context(cls, context_id: str) -> str:
        return cls.CONTEXT.format(context_id=context_id)

    @classmethod
    def login_fail(cls, account: str) -> str:
        return cls.LOGIN_FAIL.format(account=account)

    @classmethod
    def jwt_blacklist(cls, jti: str) -> str:
        return cls.JWT_BLACKLIST.format(jti=jti)

    @classmethod
    def rate_limit(cls, scope: str, key: str) -> str:
        return cls.RATE_LIMIT.format(scope=scope, key=key)


class JwtClaim:
    SUB = "sub"
    SID = "sid"
    ROLE = "role"
    JTI = "jti"
    IAT = "iat"
    EXP = "exp"


class Role:
    GUEST = "guest"
    USER = "user"
    VIP = "vip"
    ADMIN = "admin"


class Message:
    """对外提示文案：中文写在这里，错误码只负责标识。"""

    UNAUTHORIZED = "未登录或登录已过期"
    FORBIDDEN = "没有权限执行该操作"
    ACCOUNT_OR_PASSWORD_INVALID = "账号或密码错误"
    LOGIN_LOCKED = "登录失败次数过多，请稍后再试"
    ACCOUNT_EXISTS = "账号已存在"
    CONTEXT_EXPIRED = "上下文已过期，请重新拍照"
    RECOGNIZE_BUSY = "识别繁忙，请稍后重试"
    RECOGNIZE_TIMEOUT = "识别超时，请重试"
    MODEL_NOT_READY = "识别服务尚未就绪"
    KG_UNAVAILABLE = "知识内容暂不可用"
    NOT_FOUND = "资源不存在"
    INTERNAL_ERROR = "服务内部异常"
