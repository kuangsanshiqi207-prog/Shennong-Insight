"""nginx 风格本地反向代理：一个入口，按路径分流到两个上游。

单一入口 http://127.0.0.1:8090
  默认（静态 + /api/herbs、/api/formulas 等） -> 图谱 dev_server :8091
  /api/recognize                                 -> FastAPI 真识别后端 :8000（游客/用户 JWT）
  /api/qa                                        -> FastAPI 真问答后端 :8000（游客/用户 JWT）
  /api/auth/*                                    -> FastAPI 账号接口 :8000（透传用户 JWT）

用法：
    SN_JWT_SECRET=<与后端一致> python web/proxy.py [--port 8090]

依赖：httpx（requirements.txt 已含）。
"""
import argparse
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from uuid import uuid4

import httpx

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

UPSTREAM_WEB = "http://127.0.0.1:8091"  # web/dev_server.py：静态 + 图谱接口
UPSTREAM_APP = "http://127.0.0.1:8000"  # FastAPI：/v1/recognize /v1/qa/ask


def _guest_token() -> str:
    from app.core.constants import Role
    from app.core.security import issue_token

    token, _ = issue_token(role=Role.GUEST, session_id=uuid4().hex, ttl=7 * 24 * 3600)
    return token


TOKEN = _guest_token()

# 复用同一个 Client：httpx.request() 每次新建 Client 约 +570ms（Windows 上尤甚）
CLIENT = httpx.Client(timeout=30.0)


class Proxy(BaseHTTPRequestHandler):
    server_version = "ShennongProxy/1.0"

    def _forward(self, method: str):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""

        if self.path.startswith("/api/recognize"):
            url = UPSTREAM_APP + "/v1/recognize"
            headers = {"Authorization": self.headers.get("Authorization") or f"Bearer {TOKEN}"}
            if self.headers.get("Content-Type"):
                headers["Content-Type"] = self.headers["Content-Type"]
        elif self.path.startswith("/api/qa"):
            url = UPSTREAM_APP + "/v1/qa/ask"
            headers = {"Authorization": self.headers.get("Authorization") or f"Bearer {TOKEN}"}
            if self.headers.get("Content-Type"):
                headers["Content-Type"] = self.headers["Content-Type"]
        elif self.path.startswith("/api/auth/"):
            url = UPSTREAM_APP + "/v1/auth/" + self.path[len("/api/auth/"):]
            headers = {k: v for k, v in self.headers.items()
                       if k.lower() in ("authorization", "content-type", "accept")}
        else:
            url = UPSTREAM_WEB + self.path
            headers = {k: v for k, v in self.headers.items()
                       if k.lower() in ("content-type", "accept")}

        r = CLIENT.request(method, url, content=body, headers=headers)

        self.send_response(r.status_code)
        if r.headers.get("Content-Type"):
            self.send_header("Content-Type", r.headers["Content-Type"])
        self.send_header("Content-Length", str(len(r.content)))
        self.end_headers()
        self.wfile.write(r.content)

    def do_GET(self):
        self._forward("GET")

    def do_POST(self):
        self._forward("POST")

    def log_message(self, fmt, *args):
        sys.stderr.write("[proxy] %s\n" % (fmt % args))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8090)
    args = ap.parse_args()

    httpd = ThreadingHTTPServer((args.host, args.port), Proxy)
    print(f"[proxy] http://{args.host}:{args.port}")
    print(f"        /api/recognize -> {UPSTREAM_APP}/v1/recognize")
    print(f"        others         -> {UPSTREAM_WEB}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
        httpd.server_close()


if __name__ == "__main__":
    main()
