"""JWT：签发、解析、吊销。

三种主体：游客（只有 session_id）、登录用户（user_id）、管理员（role=admin）。
依赖：PyJWT（pip install PyJWT）。
"""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass

import jwt

from .config import JWT_SECRET_PLACEHOLDER, settings
from .constants import JwtClaim, Role
from .exceptions import TokenRevoked, Unauthorized

ALGORITHM = "HS256"

#: 骨架用内存集合；生产替换为 Redis（key 见 constants.RedisKey.JWT_BLACKLIST）
_revoked: set[str] = set()


@dataclass(frozen=True)
class Principal:
    role: str
    user_id: str | None = None
    session_id: str | None = None
    jti: str | None = None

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
    if jti in _revoked:
        raise TokenRevoked("token 已登出")

    role = payload.get(JwtClaim.ROLE, Role.GUEST)
    return Principal(
        role=role,
        user_id=payload.get(JwtClaim.SUB) if role != Role.GUEST else None,
        session_id=payload.get(JwtClaim.SID),
        jti=jti,
    )


def revoke(principal: Principal) -> None:
    """登出：把 jti 放进黑名单（生产用 Redis，TTL 设为 token 剩余有效期）。"""
    if principal.jti:
        _revoked.add(principal.jti)


def is_revoked(jti: str | None) -> bool:
    return bool(jti) and jti in _revoked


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
