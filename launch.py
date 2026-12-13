"""神农智鉴 · 三模块启动器

只做一件事：把项目里**已经存在**的三个后端拉起来，并等它们就绪。
本文件不含任何业务逻辑，也不实现任何接口——三个进程都是现成的实现：

  1. app.main:app          识别 / 账号 / 真问答（FastAPI）     → 127.0.0.1:8000
  2. web/dev_server.py     图谱 / 静态页 / 古籍检索             → 127.0.0.1:8091
  3. web/proxy.py          统一入口，按路径分流到上面两个        → 127.0.0.1:8090

浏览器只需要访问 proxy（8090），其余两个由它转发。

用法：
    python launch.py                 # 模拟识别模式（默认）
    python launch.py --real          # 走真识别（需要 ONNX 模型）
    python launch.py --no-browser    # 不自动开浏览器
    python launch.py --mock 0        # 等价于 --real
    python launch.py --app-port 8100 --web-port 8191 --proxy-port 8090
"""
from __future__ import annotations

import argparse
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
import webbrowser

ROOT = os.path.dirname(os.path.abspath(__file__))


# ---------------------------------------------------------------- 工具
def venv_python() -> str:
    """优先用项目自带虚拟环境的解释器。"""
    candidates = [
        os.path.join(ROOT, ".venv", "Scripts", "python.exe"),   # Windows
        os.path.join(ROOT, ".venv", "bin", "python"),           # POSIX
    ]
    for path in candidates:
        if os.path.exists(path):
            return path
    return sys.executable


def port_open(host: str, port: int, timeout: float = 0.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def wait_port(host: str, port: int, timeout: float = 40.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if port_open(host, port):
            return True
        time.sleep(0.3)
    return False


def pump(proc: subprocess.Popen, label: str) -> threading.Thread:
    """把子进程输出转发到控制台，带前缀。"""

    def run() -> None:
        try:
            for line in proc.stdout:  # type: ignore[union-attr]
                sys.stdout.write(f"[{label}] {line}")
                sys.stdout.flush()
        except Exception:
            pass

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread


# ---------------------------------------------------------------- 主流程
def main() -> int:
    parser = argparse.ArgumentParser(description="神农智鉴三模块启动器")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--app-port", type=int, default=8000, help="FastAPI")
    parser.add_argument("--web-port", type=int, default=8091, help="dev_server")
    parser.add_argument("--proxy-port", type=int, default=8090, help="统一入口")
    parser.add_argument("--mock", type=int, default=1, choices=(0, 1),
                        help="1=模拟识别（默认），0=真识别")
    parser.add_argument("--real", action="store_true", help="等价于 --mock 0")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()

    mock_mode = "0" if args.real else str(args.mock)
    python = venv_python()

    # 三个进程必须共用同一个 JWT 密钥，否则 proxy 签发的游客 token 后端不认
    env = os.environ.copy()
    env.setdefault("SN_JWT_SECRET", secrets.token_urlsafe(48))
    env["SN_MOCK_MODE"] = mock_mode
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"

    plan = [
        {
            "label": "app  ",
            "desc": "识别 / 账号 / 真问答",
            "port": args.app_port,
            "cmd": [python, "-m", "uvicorn", "app.main:app",
                    "--host", args.host, "--port", str(args.app_port),
                    "--log-level", "warning"],
        },
        {
            "label": "web  ",
            "desc": "图谱 / 静态页 / 古籍",
            "port": args.web_port,
            "cmd": [python, os.path.join("web", "dev_server.py"),
                    "--host", args.host, "--port", str(args.web_port)],
        },
        {
            "label": "proxy",
            "desc": "统一入口",
            "port": args.proxy_port,
            "cmd": [python, os.path.join("web", "proxy.py"),
                    "--host", args.host, "--port", str(args.proxy_port)],
            # proxy 要转发到上面两个，必须最后起
            "after": [args.app_port, args.web_port],
        },
    ]

    print("=" * 64)
    print("  神农智鉴 · 三模块启动")
    print("=" * 64)
    print(f"  解释器   {python}")
    print(f"  识别模式 {'模拟（不加载模型）' if mock_mode == '1' else '真实现（需 ONNX 模型）'}")
    print(f"  入口     http://{args.host}:{args.proxy_port}/")
    print(f"  图谱     http://{args.host}:{args.web_port}/api/herbs")
    print(f"  接口文档 http://{args.host}:{args.app_port}/docs")
    print("=" * 64)

    # 端口预检
    for item in plan:
        if port_open(args.host, item["port"]):
            print(f"[错误] 端口 {item['port']} 已被占用（{item['desc']}）")
            return 1

    procs: list[tuple[str, subprocess.Popen]] = []
    try:
        for item in plan:
            for dep in item.get("after", []):
                if not wait_port(args.host, dep):
                    print(f"[错误] 依赖端口 {dep} 未就绪")
                    return 1

            print(f"[启动] {item['desc']:<20} 端口 {item['port']}")
            proc = subprocess.Popen(
                item["cmd"],
                cwd=ROOT,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
            )
            procs.append((item["label"], proc))
            pump(proc, item["label"])

            if not wait_port(args.host, item["port"]):
                print(f"[错误] {item['desc']} 启动超时")
                return 1
            print(f"[就绪] {item['desc']:<20} -> http://{args.host}:{item['port']}")

        url = f"http://{args.host}:{args.proxy_port}/"
        print()
        print("=" * 64)
        print(f"  全部就绪 → {url}")
        print("  按 Ctrl+C 停止全部服务")
        print("=" * 64)

        if not args.no_browser:
            webbrowser.open(url)

        # 常驻：任一子进程退出就收尾
        while True:
            for label, proc in procs:
                code = proc.poll()
                if code is not None:
                    print(f"\n[{label}] 已退出（code={code}），开始关闭其余进程")
                    return 1
            time.sleep(1)

    except KeyboardInterrupt:
        print("\n收到 Ctrl+C，正在停止…")
        return 0
    finally:
        for label, proc in procs:
            if proc.poll() is None:
                proc.terminate()
        deadline = time.time() + 8
        for label, proc in procs:
            remaining = max(0.5, deadline - time.time())
            try:
                proc.wait(timeout=remaining)
            except subprocess.TimeoutExpired:
                proc.kill()
        print("全部已停止")


if __name__ == "__main__":
    raise SystemExit(main())
