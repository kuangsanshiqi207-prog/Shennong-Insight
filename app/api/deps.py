"""鉴权依赖：用 FastAPI 依赖（Depends）做 JWT 鉴权。

- require_login  用户端：无 token / 无效 / 过期 / 已登出 → 401
- require_admin  管理端：require_login 且 role=admin，否则 403
- optional_auth  游客接口：有 token 就解析绑定，没有以 guest 放行

三者都把 Principal 绑到 ContextVar，请求结束无需手动清理：
asyncio 每请求独立上下文。
"""
from __future__ import annotations

from fastapi import Request

from app.core.constants import Message, Role
from app.core.context import bind_principal
from app.core.exceptions import Forbidden, Unauthorized
from app.core.security import Principal, decode_token

_BEARER = "Bearer "


def _extract_token(request: Request) -> str | None:
    header = request.headers.get("Authorization", "")
    if header.startswith(_BEARER):
        return header[len(_BEARER):].strip()
    return None


def _bind(principal: Principal) -> None:
    bind_principal(
        user_id=principal.user_id,
        session_id=principal.session_id,
        role=principal.role,
    )


async def require_login(request: Request) -> Principal:
    """用户端拦截器：必须带有效 token。"""
    token = _extract_token(request)
    if token is None:
        raise Unauthorized(Message.UNAUTHORIZED)
    principal = decode_token(token)  # 无效 / 过期 / 已登出在此抛
    _bind(principal)
    return principal


async def require_admin(request: Request) -> Principal:
    """管理端拦截器：必须登录且 role=admin。"""
    principal = await require_login(request)
    if principal.role != Role.ADMIN:
        raise Forbidden(Message.FORBIDDEN)
    return principal


async def optional_auth(request: Request) -> Principal:
    """游客接口：可无 token；有则解析绑定。"""
    token = _extract_token(request)
    if token is None:
        return Principal(role=Role.GUEST)
    principal = decode_token(token)
    _bind(principal)
    return principal
