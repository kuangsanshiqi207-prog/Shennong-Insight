"""账号接口：注册 / 登录 / 登出 / 我的信息。"""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Security
from fastapi.security import HTTPBearer
from starlette.concurrency import run_in_threadpool

from app.api.deps import require_login
from app.core.context import get_request_id
from app.core.exceptions import Unauthorized
from app.core.result import ok
from app.core.security import Principal, revoke
from app.schemas.user import (
    AuthError,
    AuthResponse,
    LoginRequest,
    ProfileResponse,
    RegisterRequest,
)
from app.services.users.service import get_user_service

router = APIRouter(
    prefix="/auth", tags=["账号"], dependencies=[Security(HTTPBearer(auto_error=False))]
)


@router.post(
    "/register",
    response_model=AuthResponse,
    summary="注册并登录",
    responses={c: {"model": AuthError} for c in (409, 422)},
)
async def register(body: RegisterRequest):
    service = get_user_service()
    result = await run_in_threadpool(service.register, body.account, body.password, body.nickname)
    return ok(data=result, request_id=get_request_id())


@router.post(
    "/login",
    response_model=AuthResponse,
    summary="账号密码登录",
    responses={c: {"model": AuthError} for c in (401, 429)},
)
async def login(body: LoginRequest):
    service = get_user_service()
    result = await run_in_threadpool(service.login, body.account, body.password)
    return ok(data=result, request_id=get_request_id())


@router.post("/logout", summary="登出", responses={401: {"model": AuthError}})
async def logout(principal: Annotated[Principal, Depends(require_login)]):
    revoke(principal)
    return ok(data=None, request_id=get_request_id())


@router.get(
    "/me",
    response_model=ProfileResponse,
    summary="当前用户信息",
    responses={401: {"model": AuthError}},
)
async def me(principal: Annotated[Principal, Depends(require_login)]):
    if not principal.user_id:
        raise Unauthorized()
    service = get_user_service()
    user = await run_in_threadpool(service.profile, principal.user_id)
    return ok(data=user, request_id=get_request_id())
