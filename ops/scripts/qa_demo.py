"""Issue a temporary local guest context without exposing a token-minting route."""
import asyncio
import json
from uuid import uuid4

from app.core.config import settings
from app.core.constants import Role
from app.core.security import issue_token
from app.services.context.runtime import contexts
from app.services.context.scope import Scope


async def create_demo():
    if not settings.mock_mode:
        raise RuntimeError("Demo requires SN_MOCK_MODE=true")
    sid = uuid4().hex
    token, _ = issue_token(role=Role.GUEST, session_id=sid, ttl=settings.context_ttl_seconds)
    uid = await contexts("guest:" + sid).create(Scope("甘草", entries=("甘草",)))
    return {"token": token, "context_id": uid}


if __name__ == "__main__":
    print(json.dumps(asyncio.run(create_demo())))
