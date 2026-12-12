"""识别入口：拍照识别并挂接知识（主链路 R1）。"""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Request, Security, UploadFile
from fastapi.security import HTTPBearer
from starlette.concurrency import run_in_threadpool

from app.api.deps import require_login
from app.core.context import get_request_id
from app.core.exceptions import ModelNotReady, Unauthorized
from app.core.result import ok
from app.core.security import Principal
from app.schemas.recognize import RecognizeError, RecognizeResponse

router = APIRouter(
    prefix="/recognize", tags=["识别"], dependencies=[Security(HTTPBearer(auto_error=False))]
)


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
):
    if principal.user_id:
        owner = "user:" + principal.user_id
    elif principal.session_id:
        owner = "guest:" + principal.session_id
    else:
        raise Unauthorized()

    runtime = getattr(request.app.state, "recognition_runtime", None)
    if runtime is None:
        raise ModelNotReady()

    images = [await f.read() for f in files]
    service = await run_in_threadpool(runtime.service, owner)
    result = await service.recognize_and_attach(images, text=text, top_k=top_k)
    return ok(data=result, request_id=get_request_id())
