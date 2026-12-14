"""图谱查询入口：药材列表 / 知识卡片 / 方剂 / 配伍禁忌。

数据来自 app/services/kg（本地快照，不依赖 Neo4j）。
挂载方式见下方注释；本文件只新增，不改动其他文件。
"""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from app.api.deps import optional_auth
from app.core.context import get_request_id
from app.core.exceptions import NotFound
from app.core.result import ok

#: main.py 里 app.include_router(kg_router, prefix="/v1")
router = APIRouter(tags=["图谱"])


def _kg(request: Request):
    """取 lifespan 里装配的图谱服务。"""
    service = getattr(request.app.state, "kg", None)
    if service is None:
        raise NotFound("图谱服务未加载")
    return service


# ---------------- 药材 ----------------
@router.get("/herbs", summary="药材列表（分页 + 筛选）")
async def list_herbs(
    request: Request,
    principal: Annotated[object, Depends(optional_auth)],
    q: str = Query("", max_length=50, description="按中文名或拉丁名模糊搜索"),
    page: int = Query(0, ge=0, description="从 0 开始的页码"),
    size: int = Query(24, ge=1, le=100),
    tox: str = Query("", pattern="^(|toxic|safe)$", description="toxic=仅毒性，safe=仅无毒"),
):
    data = _kg(request).list_herbs(query=q, page=page, size=size, tox=tox)
    return ok(data=data, request_id=get_request_id())


@router.get("/herb/candidates", summary="同一植物的全部入药部位")
async def herb_candidates(
    request: Request,
    principal: Annotated[object, Depends(optional_auth)],
    plant: str = Query(..., min_length=1, max_length=50,
                       description="植物名 / 植物 id / 药材名，如 桑、morus-alba-l、桑叶"),
):
    """识别只给出植物名时，用本接口拿到该植物入药的全部药材（不猜部位）。

    注意：本路由必须声明在 ``/herb/{herb_id}`` 之前，否则会被路径参数吞掉。
    """
    items = _kg(request).list_candidates(plant)
    return ok(data={"plant": plant, "total": len(items), "items": items},
              request_id=get_request_id())


@router.get("/herb/{herb_id}", summary="药材知识卡片")
async def herb_card(
    herb_id: str,
    request: Request,
    principal: Annotated[object, Depends(optional_auth)],
):
    card = await _kg(request).get_card(herb_id)
    if card is None:
        raise NotFound(f"未找到药材：{herb_id}")
    return ok(data=card, request_id=get_request_id())


@router.get("/herb/{herb_id}/formulas", summary="含该药材的经典方剂 Top-K")
async def herb_formulas(
    herb_id: str,
    request: Request,
    principal: Annotated[object, Depends(optional_auth)],
    top_k: int = Query(5, ge=1, le=50),
):
    data = await _kg(request).get_formulas(herb_id, top_k)
    return ok(data=data, request_id=get_request_id())


@router.post("/herb/taboo", summary="组合配伍禁忌校验")
async def herb_taboo(
    request: Request,
    herb_ids: list[str],
    principal: Annotated[object, Depends(optional_auth)],
):
    data = await _kg(request).check_taboo(herb_ids)
    return ok(data=data, request_id=get_request_id())


# ---------------- 方剂 ----------------
@router.get("/formulas", summary="方剂列表（分页）")
async def list_formulas(
    request: Request,
    principal: Annotated[object, Depends(optional_auth)],
    q: str = Query("", max_length=50, description="按方名模糊搜索"),
    page: int = Query(0, ge=0),
    size: int = Query(24, ge=1, le=100),
):
    data = _kg(request).list_formulas(query=q, page=page, size=size)
    return ok(data=data, request_id=get_request_id())


@router.get("/formula/{formula_id}", summary="方剂详情（含组成）")
async def formula_detail(
    formula_id: str,
    request: Request,
    principal: Annotated[object, Depends(optional_auth)],
):
    data = _kg(request).get_formula(formula_id)
    if data is None:
        raise NotFound(f"未找到方剂：{formula_id}")
    return ok(data=data, request_id=get_request_id())
