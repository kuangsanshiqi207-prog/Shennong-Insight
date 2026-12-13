"""神农智鉴 · 统一启动入口

在 `app.main:app` 的基础上补齐，**不修改任何已有文件**：

  1. 挂载图谱路由  /v1/* 与 /api/*（后者供现有前端使用）
  2. 装配图谱服务  app.state.kg
  3. 补两个前端兼容接口  /api/recognize、/api/qa
  4. 托管前端静态文件（web/）

启动：
    python run_backend.py
    python run_backend.py --port 8001 --reload
"""
from __future__ import annotations

import argparse
import os
import sys
import uuid

_ROOT = os.path.dirname(os.path.abspath(__file__))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

# 默认把图谱快照指给 RAG 的 SnapshotKG（可在环境变量里覆盖）
os.environ.setdefault(
    "SN_KG_SNAPSHOT_DIR",
    os.path.join(_ROOT, "app", "services", "kg", "snapshot"),
)

from fastapi import File, Form, UploadFile                      # noqa: E402

from app.main import app                                        # noqa: E402
from app.api.routes.user.kg import router as kg_router          # noqa: E402
from app.services.kg.service import get_service                 # noqa: E402

KG = get_service()


def _resolve_herb_id(raw_id: str | None, name: str | None) -> str | None:
    """识别模块给的 herb_id 可能不在图谱里（如 mock 的 'mentha'），回退按名称找。"""
    if raw_id and raw_id in KG._api.herb_by_id:
        return raw_id
    if name:
        herb = KG._api.herb_by_name.get(name)
        if herb:
            return herb["id"]
    return None


def compose() -> None:
    # ---------- 1) 图谱路由：/v1 为准，/api 兼容前端 ----------
    app.include_router(kg_router, prefix="/v1")
    app.include_router(kg_router, prefix="/api")

    # 三元库管理路由（读写），同样挂 /api 供前端管理页调用
    from app.api.routes.user.kg_admin import router as kg_admin_router

    app.include_router(kg_admin_router, prefix="/api")

    # 账号路由也补 /api 别名（前端登录注册走 /api/auth/*）
    from app.api.routes.user.auth import router as auth_router

    app.include_router(auth_router, prefix="/api")

    # ---------- 2) 图谱服务 ----------
    app.state.kg = KG

    # ---------- 3) 前端兼容接口 ----------
    @app.get("/api/stats", tags=["图谱"])
    async def api_stats():
        return {
            "herbs": len(KG._api.kg["nodes"]["herb"]),
            "formulas": len(KG._api.kg["nodes"]["formula"]),
        }

    @app.post("/api/recognize", tags=["识别"])
    async def api_recognize(
        files: list[UploadFile] = File(...),
        top_k: int = Form(3),
    ):
        """复用 MockRecognitionService，并挂上知识卡。真模型接入后替换 service。"""
        from app.services.recognition.mock import MockRecognitionService

        images = [await f.read() for f in files]
        result = await MockRecognitionService().extract(images, top_k=top_k)

        card = None
        if result["results"]:
            top = result["results"][0]
            hid = _resolve_herb_id(top.get("herb_id"), top.get("name"))
            if hid:
                card = await KG.get_card(hid)
                top["herb_id"] = hid       # 回填真实 id，前端才能跳详情

        return {
            "code": 0, "message": "OK",
            "data": {**result, "context_id": uuid.uuid4().hex,
                     "card": card, "degraded": False},
            "request_id": uuid.uuid4().hex, "timestamp": "",
        }

    @app.post("/api/qa", tags=["问答"])
    async def api_qa(payload: dict):
        """基于图谱的规则回答（不含 LLM）。真问答走 /v1/qa/ask。"""
        question = (payload.get("question") or "").strip()
        herb_id = payload.get("herb_id")
        if not question:
            return {"code": 400, "message": "EMPTY_QUESTION", "data": {}}

        herbs = KG._api.kg["nodes"]["herb"]
        hits = [h for h in herbs if h["name"] and len(h["name"]) >= 2 and h["name"] in question]
        herb = max(hits, key=lambda h: len(h["name"])) if hits else None
        if herb is None and herb_id:
            herb = KG._api.herb_by_id.get(herb_id)

        if herb:
            card = await KG.get_card(herb["id"])
            answer = (
                f"关于「{card['name']}」：\n"
                f"· 性味：{card.get('nature') or '暂无'}\n"
                f"· 功效：{'、'.join(card.get('effects') or []) or '暂无'}\n"
                f"· 主治：{'、'.join(card.get('indications') or []) or '暂无'}\n"
            )
            if card.get("contraindications"):
                answer += f"· 注意：{'；'.join(card['contraindications'])}\n"
            answer += "\n（依据《中国药典》2020年版·一部；具体用药请咨询执业中医师。）"
            citation = f"《中国药典》2020年版·一部·{card['name']}"
            route = "KG"
        else:
            answer = "暂时没能在图谱中找到与问题对应的药材。可以试试直接说出药材名。"
            citation = ""
            route = "REFUSE"

        return {
            "code": 0, "message": "OK",
            "data": {"answer": answer, "citations": [citation] if citation else [],
                     "refused": False, "reason": "", "route": route,
                     "evidence_count": 1 if herb else 0},
            "request_id": uuid.uuid4().hex, "timestamp": "",
        }

    # ---------- 4) 前端静态文件（必须在所有路由之后） ----------
    web_dir = os.path.join(_ROOT, "web")
    if os.path.isdir(web_dir):
        from fastapi.staticfiles import StaticFiles

        app.mount("/", StaticFiles(directory=web_dir, html=True), name="web")


compose()


def main() -> None:
    parser = argparse.ArgumentParser(description="神农智鉴后端启动器")
    parser.add_argument("--host", default=os.getenv("SN_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.getenv("SN_PORT", "8000")))
    parser.add_argument("--reload", action="store_true", help="开发模式热重载")
    parser.add_argument("--log-level", default="info")
    args = parser.parse_args()

    import uvicorn

    mock = os.getenv("SN_MOCK_MODE", "1").strip().lower() in {"1", "true", "yes", "on"}
    print("=" * 58)
    print("  神农智鉴 · 知识图谱 + 识别 + 问答")
    print("=" * 58)
    print(f"  前端页面   http://{args.host}:{args.port}/")
    print(f"  接口文档   http://{args.host}:{args.port}/docs")
    print(f"  图谱接口   http://{args.host}:{args.port}/v1/herbs")
    print(f"  快照目录   {os.environ.get('SN_KG_SNAPSHOT_DIR')}")
    print(f"  模拟模式   {'开' if mock else '关'}")
    print("=" * 58)

    if args.reload:
        uvicorn.run("run_backend:app", host=args.host, port=args.port,
                    reload=True, log_level=args.log_level)
    else:
        uvicorn.run(app, host=args.host, port=args.port, log_level=args.log_level)


if __name__ == "__main__":
    main()
