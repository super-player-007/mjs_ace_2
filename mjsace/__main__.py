"""启动本地控制台。"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

from . import __version__
from .session import Session
from .web import AppServer

DEFAULT_PORT = 8787


def _existing_instance(host: str, port: int) -> str | None:
    try:
        with urllib.request.urlopen(f"http://{host}:{port}/api/health", timeout=0.8) as response:
            data = json.loads(response.read().decode("utf-8"))
        if data.get("ok"):
            return f"http://{host}:{port}/"
    except Exception:  # noqa: BLE001
        pass
    return None


def _open_window(url: str) -> None:
    if sys.platform != "win32":
        webbrowser.open(url)
        return
    candidates = [
        Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
        Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
    ]
    edge = next((path for path in candidates if path.is_file()), None)
    if edge:
        try:
            subprocess.Popen([str(edge), f"--app={url}", "--new-window"])
            return
        except OSError:
            pass
    webbrowser.open(url)


def _bind(session: Session, host: str, start_port: int) -> AppServer:
    last_error: OSError | None = None
    for port in range(start_port, start_port + 20):
        try:
            return AppServer((host, port), session)
        except OSError as exc:
            last_error = exc
    raise RuntimeError(f"端口 {start_port}–{start_port + 19} 都被占用了") from last_error


def main() -> int:
    parser = argparse.ArgumentParser(description="名将杀助手（独立版）")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--no-window", action="store_true", help="只启动服务，不自动打开窗口")
    args = parser.parse_args()

    existing = _existing_instance(args.host, args.port)
    if existing:
        print(f"已有控制台在运行：{existing}")
        if not args.no_window:
            _open_window(existing)
        return 0

    try:
        session = Session()
        server = _bind(session, args.host, args.port)
    except Exception as exc:  # noqa: BLE001
        print(f"启动失败：{exc}", file=sys.stderr)
        return 1
    host, port = server.server_address[:2]
    url = f"http://{host}:{port}/"
    print(f"名将杀助手 {__version__}")
    print(f"控制台：{url}")
    print("按 Ctrl+C 结束。")
    threading.Thread(target=server.serve_forever, daemon=True, name="mjs-http").start()
    if not args.no_window:
        _open_window(url)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\n正在退出……")
    finally:
        server.shutdown()
        server.server_close()
        session.disconnect()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
