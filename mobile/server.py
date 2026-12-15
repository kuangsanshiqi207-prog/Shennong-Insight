"""移动端 H5 本地服务器 + 反向代理（标准库 + httpx + app 依赖，用于签发游客 token）

作用：
  1) 托管 mobile/index.html —— 移动端单页，手机浏览器直接访问
  2) 把 /v1/* 转发到 FastAPI 后端 :8000（同源转发，规避浏览器 CORS）

启动（先确保 FastAPI 后端已在 :8000 运行）：
    python mobile/server.py            # 手机/桌面访问 http://127.0.0.1:8092
    python mobile/server.py --port 8092

手机访问：手机与电脑连同一局域网，浏览器打开 http://<电脑局域网IP>:8092
（--host 默认 0.0.0.0 监听所有网卡；首次运行 Windows 可能弹防火墙授权，点允许）

依赖：httpx；游客 token 签发复用 app.core.security（PyJWT，与后端同环境）。
"""
import argparse
import mimetypes
import os
import sys
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

import httpx

MOBILE_DIR = os.path.dirname(os.path.abspath(__file__))
# 药材图片 / 前端静态资源与 web 端共享（同一仓库），直接复用，避免重复拷贝
WEB_DIR = os.path.join(os.path.dirname(MOBILE_DIR), "web")
ROOT = os.path.dirname(MOBILE_DIR)
sys.path.insert(0, ROOT)
UPSTREAM_APP = "http://127.0.0.1:8000"

# 复用同一个 Client：httpx 每次新建 Client 在 Windows 上开销较大
CLIENT = httpx.Client(timeout=120.0)  # 识别含模型推理，超时放宽

# 游客 JWT：与 web/dev_server.py 一致——识别/问答未登录时自动带游客身份，免登录可用
try:
    from app.core.constants import Role  # noqa: E402
    from app.core.security import issue_token  # noqa: E402

    def _guest_token() -> str:
        token, _ = issue_token(role=Role.GUEST, session_id=uuid.uuid4().hex, ttl=7 * 24 * 3600)
        return token

    GUEST_TOKEN = _guest_token()
except Exception as _exc:  # app 依赖缺失时仍可托管静态资源，仅游客自动登录失效
    sys.stderr.write("[mobile] 无法签发游客 token（%s），识别/问答将要求登录。\n" % _exc)
    GUEST_TOKEN = None


class Mobile(BaseHTTPRequestHandler):
    server_version = "ShennongMobile/1.0"

    def _index(self):
        with open(os.path.join(MOBILE_DIR, "index.html"), "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _static(self):
        """托管与 web 端共享的静态资源：/images/*（药材图）与 /vendor/*（echarts 等）。"""
        path = urlparse(self.path).path
        if not (path.startswith("/images/") or path.startswith("/vendor/")):
            self.send_error(404)
            return
        full = os.path.normpath(os.path.join(WEB_DIR, path.lstrip("/")))
        if not full.startswith(WEB_DIR) or not os.path.isfile(full):
            self.send_error(404)
            return
        ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
        with open(full, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _forward(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        url = UPSTREAM_APP + self.path
        headers = {k: v for k, v in self.headers.items()
                   if k.lower() in ("authorization", "content-type", "accept", "x-request-id")}
        # 识别/问答：未登录访客自动带游客 JWT（与 web 端一致）；图谱/登录等按原样透传
        if (GUEST_TOKEN and not any(k.lower() == "authorization" for k in headers)
                and (self.path.startswith("/v1/recognize") or self.path.startswith("/v1/qa"))):
            headers["Authorization"] = "Bearer " + GUEST_TOKEN
        r = CLIENT.request(self.command, url, content=body, headers=headers)
        self.send_response(r.status_code)
        if r.headers.get("Content-Type"):
            self.send_header("Content-Type", r.headers["Content-Type"])
        self.send_header("Content-Length", str(len(r.content)))
        self.end_headers()
        self.wfile.write(r.content)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            return self._index()
        if self.path.startswith("/images/") or self.path.startswith("/vendor/"):
            return self._static()
        if self.path.startswith("/v1/"):
            return self._forward()
        self.send_error(404)

    def do_POST(self):
        if self.path.startswith("/v1/"):
            return self._forward()
        self.send_error(404)

    def log_message(self, fmt, *args):
        sys.stderr.write("[mobile] %s\n" % (fmt % args))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=8092)
    args = ap.parse_args()

    httpd = ThreadingHTTPServer((args.host, args.port), Mobile)
    print(f"[神农智鉴 mobile] http://127.0.0.1:{args.port}")
    print(f"                 /v1/* -> {UPSTREAM_APP}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
        httpd.server_close()


if __name__ == "__main__":
    main()
