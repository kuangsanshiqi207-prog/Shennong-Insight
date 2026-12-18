"""web 端本地开发服务器（零依赖，Python 标准库）

作用：托管 web/ 下的静态文件，并把 /api/* 转发到 app/services/kg 的图谱服务。
这样不启 FastAPI 也能直接看前端效果。

启动：
    python web/dev_server.py            # http://127.0.0.1:8091

注意：这是**开发用**。生产环境前端应打成静态资源，由 nginx 或 FastAPI StaticFiles 托管。
"""
import sys
import os
import json
import asyncio
import argparse
import mimetypes
import uuid

import httpx
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

WEB_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(WEB_DIR)
sys.path.insert(0, ROOT)

from app.core.config import settings  # noqa: E402
from app.services.kg.service import SnapshotKGService  # noqa: E402
from app.services.rag.search.retrieval import local_retriever  # noqa: E402

from web.classics import Classics  # noqa: E402

SERVICE = SnapshotKGService()
API = SERVICE._repo

HERBS = API.kg["nodes"]["herb"]
FORMULAS = API.kg["nodes"]["formula"]
HERB_BY_ID = API.herb_by_id
FORMULA_BY_ID = API.formula_by_id

# 产季：从 HARVEST_SEASON 边反查
SEASONS = {}
for _e in API.kg["edges"]:
    if _e["relation"] == "HARVEST_SEASON":
        SEASONS.setdefault(_e["from"], []).append(_e["to"])

SEASON_NAME = {s["id"]: s["name"] for s in API.kg["nodes"].get("season", [])}

print(f"[web] 药材 {len(HERBS)} 味, 方剂 {len(FORMULAS)} 个")


# 识别/登录转发到 FastAPI 后端 :8000（未登录访客自动带游客 JWT）
UPSTREAM_APP = "http://127.0.0.1:8000"


def _guest_token() -> str:
    from app.core.constants import Role
    from app.core.security import issue_token

    token, _ = issue_token(role=Role.GUEST, session_id=uuid.uuid4().hex, ttl=7 * 24 * 3600)
    return token


TOKEN = _guest_token()
CLIENT = httpx.Client(timeout=120.0)


def slim_herb(h):
    return {
        "herb_id": h["id"],
        "name": h["name"],
        "latin_name": h.get("latin"),
        "part": h.get("part"),
        "toxic": bool(h.get("toxic")),
        "toxicity": h.get("toxicity"),
        "effects": h.get("efficacy") or [],
        "seasons": [SEASON_NAME.get(x, x) for x in SEASONS.get(h["id"], [])],
        "image": API._image_url(h),
    }


def slim_formula(f):
    herbs = [HERB_BY_ID[x]["name"] for x in FORMULA_HERBS.get(f["id"], []) if x in HERB_BY_ID]
    return {
        "formula_id": f["id"],
        "name": f["name"],
        "composition": herbs,
        "has_taboo": bool(f.get("contraindications")),
        "contraindications": f.get("contraindications"),
    }


# CONTAINS 索引：from=方剂, to=药材
FORMULA_HERBS = {}   # 方剂 -> [药材]
HERB_FORMULAS = {}   # 药材 -> [方剂]
for _e in API.kg["edges"]:
    if _e["relation"] == "CONTAINS":
        FORMULA_HERBS.setdefault(_e["from"], []).append(_e["to"])
        HERB_FORMULAS.setdefault(_e["to"], []).append(_e["from"])


def reload_snapshot():
    """后台写入 kg.db 后刷新本进程的只读快照，避免知识卡片继续读旧数据。"""
    global API, HERBS, FORMULAS, HERB_BY_ID, FORMULA_BY_ID
    global SEASONS, SEASON_NAME, FORMULA_HERBS, HERB_FORMULAS
    SERVICE.reload()
    API = SERVICE._repo
    HERBS = API.kg["nodes"]["herb"]
    FORMULAS = API.kg["nodes"]["formula"]
    HERB_BY_ID = API.herb_by_id
    FORMULA_BY_ID = API.formula_by_id
    SEASONS = {}
    for _edge in API.kg["edges"]:
        if _edge["relation"] == "HARVEST_SEASON":
            SEASONS.setdefault(_edge["from"], []).append(_edge["to"])
    SEASON_NAME = {s["id"]: s["name"] for s in API.kg["nodes"].get("season", [])}
    FORMULA_HERBS = {}
    HERB_FORMULAS = {}
    for _edge in API.kg["edges"]:
        if _edge["relation"] == "CONTAINS":
            FORMULA_HERBS.setdefault(_edge["from"], []).append(_edge["to"])
            HERB_FORMULAS.setdefault(_edge["to"], []).append(_edge["from"])


def formula_detail(f):
    herb_ids = FORMULA_HERBS.get(f["id"], [])
    return {
        "formula_id": f["id"],
        "name": f["name"],
        "source": f.get("source"),
        "indications": f.get("indications"),
        "contraindications": f.get("contraindications"),
        "has_taboo": bool(f.get("contraindications")),
        "herb_count": len(herb_ids),
        "herb_list": [
            {"herb_id": hid, "name": HERB_BY_ID[hid]["name"], "part": HERB_BY_ID[hid].get("part")}
            for hid in herb_ids if hid in HERB_BY_ID
        ],
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "ShennongWeb/1.0"

    def _json(self, obj, status=200):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(data)

    def _file(self, path):
        if not os.path.exists(path):
            self.send_error(404)
            return
        ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
        with open(path, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype + ("; charset=utf-8" if ("text" in ctype or "javascript" in ctype) else ""))
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _forward_to_app(self, method: str):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""

        if self.path.startswith("/api/recognize"):
            url = UPSTREAM_APP + "/v1/recognize"
            headers = {"Authorization": self.headers.get("Authorization") or f"Bearer {TOKEN}"}
            if self.headers.get("Content-Type"):
                headers["Content-Type"] = self.headers["Content-Type"]
        elif self.path.startswith("/api/qa"):
            # 智能问答统一走 FastAPI 正式链路 /v1/qa/ask（与移动端一致），
            # 不再走本地 qa_bridge 的旧编排，避免两套通路结果不一致。
            url = UPSTREAM_APP + "/v1/qa/ask"
            headers = {"Authorization": self.headers.get("Authorization") or f"Bearer {TOKEN}"}
            if self.headers.get("Content-Type"):
                headers["Content-Type"] = self.headers["Content-Type"]
        elif self.path.startswith("/api/kg"):
            # 图谱管理读写都转发 /v1/kg/*；写操作需登录态，故透传 Authorization，
            # 不注入游客 token 兜底（否则游客会误拿到 401 之前的静默降级）。
            url = UPSTREAM_APP + "/v1/kg" + self.path[len("/api/kg"):]
            headers = {k: v for k, v in self.headers.items()
                       if k.lower() in ("authorization", "content-type", "accept")}
        else:  # /api/auth/*
            url = UPSTREAM_APP + "/v1/auth/" + self.path[len("/api/auth/"):]
            headers = {k: v for k, v in self.headers.items()
                       if k.lower() in ("authorization", "content-type", "accept")}

        r = CLIENT.request(method, url, content=body, headers=headers)
        # 图谱管理写操作成功后同步刷新本进程快照，知识卡片/列表无需重启即可看到新数据
        if (method in ("POST", "PUT", "DELETE")
                and self.path.startswith("/api/kg")
                and 200 <= r.status_code < 300):
            try:
                reload_snapshot()
            except Exception as exc:  # 快照刷新失败不覆盖上游响应
                sys.stderr.write("[web] 图谱快照刷新失败: %s\n" % exc)
        self.send_response(r.status_code)
        if r.headers.get("Content-Type"):
            self.send_header("Content-Type", r.headers["Content-Type"])
        self.send_header("Content-Length", str(len(r.content)))
        self.end_headers()
        self.wfile.write(r.content)

    def do_GET(self):
        if self.path.startswith("/api/auth/"):
            return self._forward_to_app("GET")
        if self.path.startswith("/api/kg"):
            return self._forward_to_app("GET")

        parsed = urlparse(self.path)
        path, qs = parsed.path, parse_qs(parsed.query)

        if path in ("/", "/index.html"):
            return self._file(os.path.join(WEB_DIR, "index.html"))
        if path.startswith("/api/"):
            return self._api_get(path, qs)

        full = os.path.normpath(os.path.join(WEB_DIR, path.lstrip("/")))
        if full.startswith(WEB_DIR):
            return self._file(full)
        self.send_error(404)

    def _api_get(self, path, qs):
        if path == "/api/classics":
            try:
                data = self.server.classics.search(qs.get("q", [""])[0].strip(),
                                                   qs.get("book", [""])[0], qs.get("page", ["0"])[0])
            except ValueError:
                return self._json({"message": "INVALID_SEARCH"}, 400)
            return self._json(data)
        if path == "/api/stats":
            return self._json({"herbs": len(HERBS), "formulas": len(FORMULAS)})

        if path == "/api/herbs":
            q = (qs.get("q") or [""])[0].strip()
            page = int((qs.get("page") or ["0"])[0])
            size = int((qs.get("size") or ["24"])[0])
            tox = (qs.get("tox") or [""])[0]
            items = HERBS
            if q:
                items = [h for h in items if q in h["name"] or q in (h.get("latin") or "")]
            if tox == "toxic":
                items = [h for h in items if h.get("toxic")]
            elif tox == "safe":
                items = [h for h in items if not h.get("toxic")]
            total = len(items)
            return self._json({"total": total,
                               "items": [slim_herb(h) for h in items[page * size:page * size + size]]})

        if path.startswith("/api/herb/"):
            hid = path[len("/api/herb/"):]
            if hid not in HERB_BY_ID:
                return self._json({"code": 404, "message": "NOT_FOUND"}, 404)
            card = asyncio.run(SERVICE.get_card(hid))
            card["related_formulas"] = [
                {"formula_id": fid,
                 "name": FORMULA_BY_ID[fid]["name"],
                 "indications": FORMULA_BY_ID[fid].get("indications")}
                for fid in HERB_FORMULAS.get(hid, []) if fid in FORMULA_BY_ID
            ]
            card["related_formula_count"] = len(card["related_formulas"])
            return self._json(card)

        if path == "/api/formulas":
            q = (qs.get("q") or [""])[0].strip()
            page = int((qs.get("page") or ["0"])[0])
            size = int((qs.get("size") or ["24"])[0])
            items = FORMULAS
            if q:
                items = [f for f in items if q in f["name"]]
            total = len(items)
            return self._json({"total": total,
                               "items": [slim_formula(f) for f in items[page * size:page * size + size]]})

        if path.startswith("/api/formula/"):
            fid = path[len("/api/formula/"):]
            f = FORMULA_BY_ID.get(fid)
            if not f:
                return self._json({"code": 404, "message": "NOT_FOUND"}, 404)
            return self._json(formula_detail(f))

        self._json({"code": 404, "message": "NOT_FOUND"}, 404)

    def do_POST(self):
        if self.path.startswith("/api/recognize") or self.path.startswith("/api/auth/") or self.path.startswith("/api/qa") or self.path.startswith("/api/kg"):
            return self._forward_to_app("POST")
        self._json({"code": 404, "message": "NOT_FOUND"}, 404)

    def do_PUT(self):
        if self.path.startswith("/api/kg"):
            return self._forward_to_app("PUT")
        self._json({"code": 404, "message": "NOT_FOUND"}, 404)

    def do_DELETE(self):
        if self.path.startswith("/api/kg"):
            return self._forward_to_app("DELETE")
        self._json({"code": 404, "message": "NOT_FOUND"}, 404)

    def log_message(self, fmt, *args):
        sys.stderr.write("[%s] %s\n" % (self.log_date_time_string(), fmt % args))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8091)
    args = ap.parse_args()

    httpd = ThreadingHTTPServer((args.host, args.port), Handler)
    httpd.classics = Classics(local_retriever(include_pending=settings.rag_mode in ("local", "course-llm")))
    print(f"[神农智鉴 web] http://{args.host}:{args.port}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
        httpd.server_close()


if __name__ == "__main__":
    main()
