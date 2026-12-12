"""应用入口：装配中间件、全局异常、健康检查与路由挂载。

启动：uvicorn app.main:app --workers 1（识别是 CPU 密集，固定单进程，
见《服务端架构设计-FastAPI.md》§3.1）。
"""
from __future__ import annotations

import logging
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request

from fastapi.exceptions import RequestValidationError
from starlette.concurrency import run_in_threadpool

from app.api.routes.user.qa import router as qa_router
from app.services.rag.runtime import QaRuntime
from app.core.config import settings
from app.core.context import get_request_id, set_request_id
from app.core.enums import ErrorCode
from app.core.exceptions import AppError
from app.core.json import ApiJSONResponse
from app.core.result import fail, ok


@asynccontextmanager
async def lifespan(app: FastAPI):
    """每进程装配一次问答服务，模拟模式不加载模型。"""
    # TODO: 非 mock 模式在此加载 InferenceEngine(settings).load()，并把实例挂到 app.state
    app.state.qa = None
    try:
        app.state.qa = await run_in_threadpool(QaRuntime)
    except (OSError, ImportError, RuntimeError, ValueError, KeyError):
        logging.getLogger(__name__).exception("QA startup failed")
    try:
        yield
    finally:
        app.state.qa = None
    # TODO: 关闭识别引擎与线程池（engine.close()）


app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    default_response_class=ApiJSONResponse,
    lifespan=lifespan,
)


# ---- 中间件：请求上下文 ----
@app.middleware("http")
async def _request_context(request: Request, call_next):
    """把 request_id 绑到 contextvar，供异常处理器与日志统一取用。"""
    request_id = request.headers.get("X-Request-Id") or uuid.uuid4().hex
    set_request_id(request_id)
    return await call_next(request)


# ---- 全局异常 ----
@app.exception_handler(AppError)
async def _app_error(request: Request, exc: AppError):
    return ApiJSONResponse(
        status_code=exc.status,
        content=fail(exc.code, exc.message, get_request_id()),
    )


@app.exception_handler(Exception)
async def _unexpected_error(request: Request, exc: Exception):
    return ApiJSONResponse(
        status_code=500,
        content=fail(ErrorCode.INTERNAL_ERROR, "服务内部异常", get_request_id()),
    )


# ---- 路由 ----
app.include_router(qa_router, prefix="/v1")


@app.exception_handler(RequestValidationError)
async def _invalid_request(request: Request, exc: RequestValidationError):
    return ApiJSONResponse(
        status_code=422,
        content=fail(ErrorCode.INVALID_PARAM, "请求参数无效", get_request_id()),
    )


# ---- 健康检查 ----
@app.get("/v1/health")
async def health():
    """进程存活探针。"""
    return ok(data={"status": "up"})


@app.get("/v1/health/ready")
async def health_ready():
    """就绪探针。TODO: 检查 DB / Redis / Neo4j 可用性；mock 模式直接 ready。"""
    return ok(data={"status": "ready"})
