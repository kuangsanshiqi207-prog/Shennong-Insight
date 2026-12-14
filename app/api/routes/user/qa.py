from typing import Annotated

from fastapi import APIRouter, Depends, Request, Security
from fastapi.security import HTTPBearer
from starlette.concurrency import run_in_threadpool

from app.api.deps import require_login
from app.core.context import get_request_id
from app.core.exceptions import RagUnavailable, Unauthorized
from app.core.result import ok
from app.core.security import Principal
from app.schemas.qa import AskError, AskRequest, AskResponse

router = APIRouter(prefix="/qa", tags=["问答"], dependencies=[Security(HTTPBearer(auto_error=False))])


@router.post("/ask", response_model=AskResponse, summary="基于识别上下文追问",
             responses={c: {"model": AskError} for c in (401, 409, 422, 503, 504)})
async def ask(body: AskRequest, request: Request, principal: Annotated[Principal, Depends(require_login)]):
    if principal.user_id:
        owner = "user:" + principal.user_id
    elif principal.session_id:
        owner = "guest:" + principal.session_id
    else:
        raise Unauthorized()
    runtime = getattr(request.app.state, "qa", None)
    if runtime is None:
        raise RagUnavailable()
    service = await run_in_threadpool(runtime.service, owner)
    result = await service.ask(body.context_id, body.question, entry=body.entry, web_mode=body.web_mode)
    return ok(data=result, request_id=get_request_id())
