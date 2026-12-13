"""移动端 H5 本地服务器 + 反向代理（标准库 + httpx）

作用：
  1) 托管 mobile/index.html —— 移动端单页，手机浏览器直接访问
  2) 把 /v1/* 转发到 FastAPI 后端 :8000（同源转发，规避浏览器 CORS）

启动（先确保 FastAPI 后端已在 :8000 运行）：
    python mobile/server.py            # 手机/桌面访问 http://127.0.0.1:8092
    python mobile/server.py --port 8092

手机访问：手机与电脑连同一局域网，浏览器打开 http://<电脑局域网IP>:8092
（--host 默认 0.0.0.0 监听所有网卡；首次运行 Windows 可能弹防火墙授权，点允许）

依赖：httpx（requirements.txt 已含）。
"""
import argparse
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx

MOBILE_DIR = os.path.dirname(os.path.abspath(__file__))
UPSTREAM_APP = "http://127.0.0.1:8000"

# 复用同一个 Client：httpx 每次新建 Client 在 Windows 上开销较大
CLIENT = httpx.Client(timeout=120.0)  # 识别含模型推理，超时放宽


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

    def _forward(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        url = UPSTREAM_APP + self.path
        headers = {k: v for k, v in self.headers.items()
                   if k.lower() in ("authorization", "content-type", "accept", "x-request-id")}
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
