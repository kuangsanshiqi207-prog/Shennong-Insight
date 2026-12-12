"""请求级上下文：用 contextvars 替代 Java 的 ThreadLocal。

对应 Java 的 BaseContext。区别：asyncio 里一个线程会并发处理多个请求，
所以不能用线程局部变量，必须用 contextvar。
"""
from __future__ import annotations

from contextvars import ContextVar, Token
from dataclasses import dataclass

_request_id: ContextVar[str] = ContextVar("request_id", default="")
_user_id: ContextVar[str | None] = ContextVar("user_id", default=None)
_session_id: ContextVar[str | None] = ContextVar("session_id", default=None)
_role: ContextVar[str] = ContextVar("role", default="guest")


@dataclass(frozen=True)
class CurrentUser:
    user_id: str | None
    session_id: str | None
    role: str

    @property
    def logged_in(self) -> bool:
        return self.user_id is not None


def set_request_id(value: str) -> Token:
    return _request_id.set(value)


def get_request_id() -> str:
    return _request_id.get()


def bind_principal(*, user_id: str | None, session_id: str | None, role: str) -> tuple:
    """在中间件里绑定当前请求的身份，返回三个 token 供 reset。"""
    return (_user_id.set(user_id), _session_id.set(session_id), _role.set(role))


def reset_principal(tokens: tuple) -> None:
    t_user, t_sid, t_role = tokens
    _user_id.reset(t_user)
    _session_id.reset(t_sid)
    _role.reset(t_role)


def current_user() -> CurrentUser:
    return CurrentUser(user_id=_user_id.get(), session_id=_session_id.get(), role=_role.get())


def clear() -> None:
    _request_id.set("")
    _user_id.set(None)
    _session_id.set(None)
    _role.set("guest")
