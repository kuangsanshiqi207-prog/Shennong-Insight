"""JWT：签发、解析、吊销。

三种主体：游客（只有 session_id）、登录用户（user_id）、管理员（role=admin）。
依赖：PyJWT（pip install PyJWT）。
"""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass

import jwt

from app.integration.redis import get_sync_redis, redis_enabled

from .config import JWT_SECRET_PLACEHOLDER, settings
from .constants import JwtClaim, RedisKey, Role
from .exceptions import TokenRevoked, Unauthorized

ALGORITHM = "HS256"

#: 进程内黑名单兜底；配置 Redis 后以 Redis 为权威，本地集合始终同步写入，连接失败时降级到本地
_revoked: set[str] = set()


@dataclass(frozen=True)
class Principal:
    role: str
    user_id: str | None = None
    session_id: str | None = None
    jti: str | None = None
    exp: int | None = None

    @property
    def logged_in(self) -> bool:
        return self.user_id is not None


def _ttl_for(role: str) -> int:
    return {
        Role.GUEST: settings.jwt_ttl_guest,
        Role.USER: settings.jwt_ttl_user,
        Role.ADMIN: settings.jwt_ttl_admin,
    }.get(role, settings.jwt_ttl_user)


def issue_token(
    *,
    role: str,
    user_id: str | None = None,
    session_id: str | None = None,
    ttl: int | None = None,
) -> tuple[str, int]:
    """返回 (token, 有效期秒数)。"""
    ttl = ttl or _ttl_for(role)
    now = int(time.time())
    jti = uuid.uuid4().hex
    payload = {
        JwtClaim.SUB: user_id or session_id or jti,
        JwtClaim.ROLE: role,
        JwtClaim.SID: session_id,
        JwtClaim.JTI: jti,
        JwtClaim.IAT: now,
        JwtClaim.EXP: now + ttl,
    }
    token = jwt.encode(payload, settings.jwt_secret, algorithm=ALGORITHM)
    return token, ttl


def decode_token(token: str) -> Principal:
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[ALGORITHM])
    except jwt.ExpiredSignatureError as exc:
        raise Unauthorized("token 已过期") from exc
    except jwt.PyJWTError as exc:
        raise Unauthorized("token 无效") from exc

    jti = payload.get(JwtClaim.JTI)
    if is_revoked(jti):
        raise TokenRevoked("token 已登出")

    role = payload.get(JwtClaim.ROLE, Role.GUEST)
    return Principal(
        role=role,
        user_id=payload.get(JwtClaim.SUB) if role != Role.GUEST else None,
        session_id=payload.get(JwtClaim.SID),
        jti=jti,
        exp=payload.get(JwtClaim.EXP),
    )


def revoke(principal: Principal) -> None:
    """登出：把 jti 放进黑名单，TTL 设为 token 剩余有效期。"""
    if not principal.jti:
        return
    _revoked.add(principal.jti)  # 本地兜底始终写，Redis 不可用时仍能吊销
    if redis_enabled():
        r = get_sync_redis()
        if r is not None:
            try:
                r.set(RedisKey.jwt_blacklist(principal.jti), "1", ex=_remaining_ttl(principal))
            except Exception:
                pass  # Redis 不可用：本地集合已兜底


def _remaining_ttl(principal: Principal) -> int:
    if principal.exp:
        return max(1, int(principal.exp) - int(time.time()))
    return settings.jwt_ttl_user


def is_revoked(jti: str | None) -> bool:
    if not jti:
        return False
    if jti in _revoked:
        return True
    if redis_enabled():
        r = get_sync_redis()
        if r is not None:
            try:
                return bool(r.exists(RedisKey.jwt_blacklist(jti)))
            except Exception:
                return False  # Redis 不可用：本地集合已兜底
    return False


def ensure_jwt_secret() -> None:
    """非 dev 环境强制要求强密钥：占位默认值 / 过短则拒绝启动。

    默认 `JWT_SECRET_PLACEHOLDER` 是公开占位值，一旦带上真数据暴露即等同可被伪造
    任意 role 的 token，故生产（env != "dev"）必须在启动时显式配置。
    """
    if settings.env == "dev":
        return
    if settings.jwt_secret == JWT_SECRET_PLACEHOLDER or len(settings.jwt_secret.encode()) < 32:
        raise RuntimeError(
            "非 dev 环境必须通过 SN_JWT_SECRET 配置至少 32 字节的 JWT 密钥，禁止使用默认占位值。"
        )
