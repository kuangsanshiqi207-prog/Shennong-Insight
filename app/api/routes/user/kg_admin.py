"""图谱后台接口：三元组的增删改查、节点编辑、变更日志。

只做参数校验与权限，业务在 app/services/kg。
写操作需要登录（require_login），读操作允许游客。
"""
from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import optional_auth, require_admin
from app.core.context import get_request_id
from app.core.exceptions import InvalidParam, NotFound
from app.core.result import ok
from app.core.security import Principal
from app.integration.triplestore import (
    EDITABLE_ATTRS,
    NODE_TYPES,
    PREDICATES,
    PREDICATE_LABELS,
    KGStoreError,
)

router = APIRouter(prefix="/kg", tags=["图谱管理"])


# ---------------- 入参 ----------------
class TripleCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subject: str = Field(min_length=1, max_length=128)
    predicate: str = Field(min_length=1, max_length=32)
    object: str = Field(min_length=1, max_length=128)
    source: str = Field(default="", max_length=200)
    props: dict[str, Any] = Field(default_factory=dict)


class TripleUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subject: str | None = Field(default=None, min_length=1, max_length=128)
    predicate: str | None = Field(default=None, min_length=1, max_length=32)
    object: str | None = Field(default=None, min_length=1, max_length=128)
    source: str | None = Field(default=None, max_length=200)
    props: dict[str, Any] | None = None


class NodeUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=64)
    attrs: dict[str, Any] | None = None


def _svc(request: Request):
    service = getattr(request.app.state, "kg", None)
    if service is None:
        raise NotFound("图谱服务未加载")
    return service


def _actor(principal: Principal) -> str:
    return principal.user_id or principal.session_id or "anonymous"


# ---------------- 读 ----------------
@router.get("/stats", summary="三元库统计")
async def kg_stats(request: Request, principal: Annotated[object, Depends(optional_auth)]):
    return ok(data=_svc(request).stats(), request_id=get_request_id())


@router.get("/schema", summary="可用的节点类型与谓词")
async def kg_schema(request: Request, principal: Annotated[Principal, Depends(require_admin)]):
    return ok(data={
        "node_types": list(NODE_TYPES),
        "predicates": list(PREDICATES),
        "predicate_labels": PREDICATE_LABELS,
        "editable_attrs": list(EDITABLE_ATTRS),
    }, request_id=get_request_id())


@router.get("/triples", summary="三元组列表（条件筛选 + 分页）")
async def list_triples(
    request: Request,
    principal: Annotated[object, Depends(optional_auth)],
    subject: str = Query("", max_length=128),
    predicate: str = Query("", max_length=32),
    object: str = Query("", max_length=128),
    page: int = Query(0, ge=0),
    size: int = Query(50, ge=1, le=200),
):
    data = _svc(request).list_triples(
        subject=subject, predicate=predicate, object_=object, page=page, size=size
    )
    return ok(data=data, request_id=get_request_id())


@router.get("/nodes", summary="实体列表")
async def list_nodes(
    request: Request,
    principal: Annotated[object, Depends(optional_auth)],
    type: str = Query("", max_length=16),
    q: str = Query("", max_length=64),
    page: int = Query(0, ge=0),
    size: int = Query(50, ge=1, le=200),
):
    data = _svc(request).list_nodes(ntype=type, q=q, page=page, size=size)
    return ok(data=data, request_id=get_request_id())


@router.get("/nodes/{node_id}", summary="实体详情")
async def get_node(
    node_id: str,
    request: Request,
    principal: Annotated[object, Depends(optional_auth)],
):
    data = _svc(request).get_node(node_id)
    if data is None:
        raise NotFound(f"节点不存在：{node_id}")
    return ok(data=data, request_id=get_request_id())


@router.get("/nodes/{node_id}/neighbors", summary="实体一阶邻域")
async def node_neighbors(
    node_id: str,
    request: Request,
    principal: Annotated[object, Depends(optional_auth)],
):
    data = _svc(request).neighbors(node_id)
    if data.get("node") is None:
        raise NotFound(f"节点不存在：{node_id}")
    return ok(data=data, request_id=get_request_id())


@router.get("/changelog", summary="变更日志")
async def changelog(
    request: Request,
    principal: Annotated[Principal, Depends(require_admin)],
    page: int = Query(0, ge=0),
    size: int = Query(50, ge=1, le=200),
):
    data = _svc(request).changelog(page=page, size=size)
    return ok(data=data, request_id=get_request_id())


# ---------------- 写 ----------------
@router.post("/triples", summary="新增三元组")
async def create_triple(
    body: TripleCreate,
    request: Request,
    principal: Annotated[Principal, Depends(require_admin)],
):
    try:
        row = _svc(request).add_triple(
            body.subject, body.predicate, body.object,
            source=body.source, props=body.props, actor=_actor(principal),
        )
    except KGStoreError as exc:
        raise InvalidParam(str(exc)) from exc
    return ok(data=row, request_id=get_request_id())


@router.put("/triples/{triple_id}", summary="修改三元组")
async def update_triple(
    triple_id: int,
    body: TripleUpdate,
    request: Request,
    principal: Annotated[Principal, Depends(require_admin)],
):
    try:
        row = _svc(request).update_triple(
            triple_id,
            subject=body.subject, predicate=body.predicate, object_=body.object,
            source=body.source, props=body.props, actor=_actor(principal),
        )
    except KGStoreError as exc:
        raise InvalidParam(str(exc)) from exc
    return ok(data=row, request_id=get_request_id())


@router.delete("/triples/{triple_id}", summary="删除三元组")
async def delete_triple(
    triple_id: int,
    request: Request,
    principal: Annotated[Principal, Depends(require_admin)],
):
    ok_deleted = _svc(request).delete_triple(triple_id, actor=_actor(principal))
    if not ok_deleted:
        raise NotFound(f"三元组不存在：{triple_id}")
    return ok(data={"deleted": triple_id}, request_id=get_request_id())


@router.put("/nodes/{node_id}", summary="修改实体（名称 / 属性）")
async def update_node(
    node_id: str,
    body: NodeUpdate,
    request: Request,
    principal: Annotated[Principal, Depends(require_admin)],
):
    try:
        row = _svc(request).update_node(
            node_id, name=body.name, attrs=body.attrs, actor=_actor(principal)
        )
    except KGStoreError as exc:
        raise InvalidParam(str(exc)) from exc
    return ok(data=row, request_id=get_request_id())


@router.post("/export", summary="导出为原 JSON 结构")
async def export_graph(
    request: Request,
    principal: Annotated[Principal, Depends(require_admin)],
):
    graph = _svc(request).export_graph()
    return ok(data={
        "meta": graph.get("meta"),
        "node_count": sum(len(v) for v in (graph.get("nodes") or {}).values()),
        "edge_count": len(graph.get("edges") or []),
    }, request_id=get_request_id())
