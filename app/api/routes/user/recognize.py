"""识别入口：拍照识别并挂接知识（主链路 R1）。"""
from __future__ import annotations

import io
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Request, Security, UploadFile
from fastapi.security import HTTPBearer
from PIL import Image
from starlette.concurrency import run_in_threadpool

from app.api.deps import require_login
from app.core.config.recognition import (
    ALLOWED_FORMATS,
    MAX_IMAGE_BYTES,
    MAX_IMAGES,
    MAX_LONG_EDGE,
    MAX_TEXT_LEN,
    MAX_TOTAL_BYTES,
    MAX_TOP_K,
    MIN_SIDE,
)
from app.core.context import get_request_id
from app.core.exceptions import (
    ImageTooLarge,
    InvalidImage,
    InvalidParam,
    ModelNotReady,
    Unauthorized,
    UnsupportedFormat,
)
from app.core.result import ok
from app.core.security import Principal
from app.schemas.recognize import RecognizeError, RecognizeResponse

router = APIRouter(
    prefix="/recognize", tags=["识别"], dependencies=[Security(HTTPBearer(auto_error=False))]
)

def _validate_image(raw: bytes) -> None:
    """校验格式与分辨率（FR-IMG-02），不通过抛 400，不进推理。"""
    try:
        img = Image.open(io.BytesIO(raw))
    except Exception:
        raise InvalidImage("无法解析图片")
    fmt = (img.format or "").upper()
    if fmt not in ALLOWED_FORMATS:
        raise UnsupportedFormat(f"仅支持 JPEG / PNG / WebP，收到 {fmt or '未知格式'}")
    w, h = img.size
    if min(w, h) < MIN_SIDE:
        raise InvalidImage(f"分辨率过低：最短边 {min(w, h)}px，需 ≥ {MIN_SIDE}px")
    if max(w, h) > MAX_LONG_EDGE:
        raise InvalidImage(f"长边 {max(w, h)}px 超过 {MAX_LONG_EDGE}px 上限")
    try:
        img.load()  # 触发真正解码，捕获损坏图
    except Exception:
        raise InvalidImage("图片数据损坏，无法解析")


@router.post(
    "",
    response_model=RecognizeResponse,
    summary="拍照识别并挂接知识",
    responses={c: {"model": RecognizeError} for c in (401, 422, 429, 503, 504)},
)
async def recognize(
    request: Request,
    files: Annotated[list[UploadFile], File(...)],
    principal: Annotated[Principal, Depends(require_login)],
    text: Annotated[str | None, Form()] = None,
    top_k: Annotated[int | None, Form()] = None,
    context_id: Annotated[str | None, Form()] = None,
):
    if principal.user_id:
        owner = "user:" + principal.user_id
    elif principal.session_id:
        owner = "guest:" + principal.session_id
    else:
        raise Unauthorized()

    if not files:
        raise InvalidParam("至少上传一张图片")
    if len(files) > MAX_IMAGES:
        raise InvalidParam(f"单次最多上传 {MAX_IMAGES} 张图片")
    if top_k is not None and not 1 <= top_k <= MAX_TOP_K:
        raise InvalidParam(f"top_k 需在 1~{MAX_TOP_K} 之间")
    if text is not None and len(text) > MAX_TEXT_LEN:
        raise InvalidParam(f"文字描述不超过 {MAX_TEXT_LEN} 字")

    images: list[bytes] = []
    total = 0
    for f in files:
        raw = await f.read()
        if not raw:
            raise InvalidImage("图片内容为空")
        if len(raw) > MAX_IMAGE_BYTES:
            raise ImageTooLarge(f"单图超过 {MAX_IMAGE_BYTES // (1024 * 1024)}MB 上限")
        total += len(raw)
        if total > MAX_TOTAL_BYTES:
            raise ImageTooLarge(f"单次请求总大小超过 {MAX_TOTAL_BYTES // (1024 * 1024)}MB 上限")
        _validate_image(raw)
        images.append(raw)

    runtime = getattr(request.app.state, "recognition_runtime", None)
    if runtime is None:
        raise ModelNotReady()

    service = await run_in_threadpool(runtime.service, owner)
    result = await service.recognize_and_attach(
        images, text=text, top_k=top_k, context_id=context_id
    )
    return ok(data=result, request_id=get_request_id())
