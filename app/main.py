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

from app.api.routes.user.auth import router as auth_router
from app.api.routes.user.kg import router as kg_router
from app.api.routes.user.kg_admin import router as kg_admin_router
from app.api.routes.user.qa import router as qa_router
from app.api.routes.user.recognize import router as recognize_router
from app.core.config import settings
from app.core.context import get_request_id, set_request_id
from app.core.enums import ErrorCode
from app.core.exceptions import AppError
from app.core.json import ApiJSONResponse
from app.core.result import fail, ok
from app.core.security import ensure_jwt_secret
from app.services.rag.runtime import QaRuntime


@asynccontextmanager
async def lifespan(app: FastAPI):
    """每进程装配一次问答服务与识别运行时；mock 模式用假识别，不加载模型。"""
    ensure_jwt_secret()
    app.state.qa = None
    try:
        app.state.qa = await run_in_threadpool(QaRuntime)
    except (OSError, ImportError, RuntimeError, ValueError, KeyError):
        logging.getLogger(__name__).exception("QA startup failed")

    # 识别运行时：mock 用 MockRecognitionService，真模式加载 ONNX 模型；
    # 两者都经 RecognitionRuntime 接会话上下文与图谱（可降级）。
    engine = None
    if settings.mock_mode:
        from app.services.recognition.mock import MockRecognitionService

        recognizer = MockRecognitionService()
    else:
        # 延迟导入：mock 模式不触碰 numpy/onnxruntime，保持轻量
        from app.services.recognition.engine import InferenceEngine
        from app.services.recognition.service import OnnxRecognitionService, load_labels

        engine = InferenceEngine(settings)
        engine.load()
        labels = load_labels(settings.labels_path)
        recognizer = OnnxRecognitionService(engine, settings, labels)

    # 图谱服务：三元库（SQLite）为权威存储，JSON 仅作播种与回退；
    # 识别后据此解析 herb_id 并出卡。
    from app.services.kg.service import get_service

    kg = get_service()
    app.state.kg = kg

    from app.services.recognition.runtime import RecognitionRuntime

    app.state.recognition_runtime = RecognitionRuntime(recognizer, kg)
    app.state.recognition_engine = engine

    try:
        yield
    finally:
        app.state.qa = None
        if engine is not None:
            engine.close()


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
app.include_router(auth_router, prefix="/v1")
app.include_router(kg_router, prefix="/v1")
app.include_router(kg_admin_router, prefix="/v1")
app.include_router(qa_router, prefix="/v1")
app.include_router(recognize_router, prefix="/v1")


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
