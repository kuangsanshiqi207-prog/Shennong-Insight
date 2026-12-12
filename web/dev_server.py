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
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

WEB_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(WEB_DIR)
sys.path.insert(0, ROOT)

from app.services.kg.service import SnapshotKGService  # noqa: E402

SERVICE = SnapshotKGService()
API = SERVICE._api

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

    def do_GET(self):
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
        parsed = urlparse(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""

        if parsed.path.endswith("/recognize"):
            return self._recognize()
        if parsed.path.endswith("/qa"):
            try:
                payload = json.loads(body.decode("utf-8")) if body else {}
            except json.JSONDecodeError:
                return self._json({"code": 400, "message": "INVALID_JSON"}, 400)
            return self._qa(payload)
        self._json({"code": 404, "message": "NOT_FOUND"}, 404)

    def _recognize(self):
        """mock：固定返回薄荷。真模型接入后替换此处。"""
        target = API.herb_by_name.get("薄荷") or HERBS[0]
        card = asyncio.run(SERVICE.get_card(target["id"]))
        results = [{
            "plant_id": target.get("plant") or target["id"],
            "herb_id": target["id"],
            "name": target["name"],
            "confidence": 0.93,
            "part": target.get("part"),
        }]
        self._json({
            "code": 0, "message": "ok",
            "data": {
                "refused": False, "reason": None,
                "results": results,
                "per_image": [{"image_id": "0", "results": results}],
                "model_version": "mock-0.1", "latency_ms": 12,
                "context_id": uuid.uuid4().hex, "card": card, "degraded": False,
            },
            "request_id": uuid.uuid4().hex, "timestamp": "",
        })

    def _qa(self, payload):
        question = (payload.get("question") or "").strip()
        herb_id = payload.get("herb_id")
        if not question:
            return self._json({"code": 400, "message": "EMPTY_QUESTION"}, 400)

        # 问题里的药材名优先
        hits = [h for h in HERBS if h["name"] and len(h["name"]) >= 2 and h["name"] in question]
        herb = max(hits, key=lambda h: len(h["name"])) if hits else None
        if not herb and herb_id:
            herb = HERB_BY_ID.get(herb_id)

        if herb:
            card = asyncio.run(SERVICE.get_card(herb["id"]))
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
        else:
            answer = "暂时没能在图谱中找到与问题对应的药材。可以试试直接说出药材名。"
            citation = ""

        self._json({
            "code": 0, "message": "ok",
            "data": {
                "answer": answer, "citations": [citation] if citation else [],
                "refused": False, "reason": "",
                "route": "KG" if herb else "REFUSE",
                "evidence_count": 1 if herb else 0,
            },
            "request_id": uuid.uuid4().hex, "timestamp": "",
        })

    def log_message(self, fmt, *args):
        sys.stderr.write("[%s] %s\n" % (self.log_date_time_string(), fmt % args))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8091)
    args = ap.parse_args()

    httpd = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"[神农智鉴 web] http://{args.host}:{args.port}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
        httpd.server_close()


if __name__ == "__main__":
    main()
