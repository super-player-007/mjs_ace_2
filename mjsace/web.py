"""本地 HTTP 控制台：静态页面 + JSON API + 设备画面。"""

from __future__ import annotations

import json
import mimetypes
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from . import __version__
from .paths import WEB
from .session import Session

MAX_BODY = 2 * 1024 * 1024


class AppServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address: tuple[str, int], session: Session):
        super().__init__(address, Handler)
        self.session = session
        self.static_dir = WEB


class Handler(BaseHTTPRequestHandler):
    server: AppServer
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003 - stdlib signature
        # 不把每个轮询请求打到终端
        return

    # ------------------------------------------------------------------ GET

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            if path == "/":
                return self._file(self.server.static_dir / "index.html", "text/html; charset=utf-8")
            if path in ("/app.js", "/style.css"):
                name = path.lstrip("/")
                mime = "text/javascript; charset=utf-8" if name.endswith(".js") else "text/css; charset=utf-8"
                return self._file(self.server.static_dir / name, mime)
            if path == "/api/bootstrap":
                payload = self.server.session.bootstrap()
                payload["version"] = __version__
                return self._json(payload)
            if path == "/api/poll":
                seq = int((parse_qs(parsed.query).get("since") or ["0"])[0] or 0)
                lines, latest = self.server.session.logs_since(seq)
                return self._json({"state": self.server.session.state(), "logs": lines, "log_seq": latest})
            if path == "/api/frame.png":
                fps = self._query_fps(parsed)
                image = self.server.session.preview_png(fps)
                if not image:
                    self.send_response(HTTPStatus.NO_CONTENT)
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    return None
                return self._bytes(image, "image/png")
            if path == "/api/stream.mjpg":
                return self._stream_mjpeg(self._query_fps(parsed))
            if path == "/api/health":
                return self._json({"ok": True, "version": __version__})
            if path.startswith("/static/"):
                name = path[len("/static/") :]
                safe = Path(name).name
                target = self.server.static_dir / safe
                if not target.is_file():
                    return self._error(HTTPStatus.NOT_FOUND, "文件不存在")
                mime = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
                return self._file(target, mime)
            return self._error(HTTPStatus.NOT_FOUND, "未找到")
        except Exception as exc:  # noqa: BLE001
            return self._error(HTTPStatus.INTERNAL_SERVER_ERROR, str(exc))

    # ------------------------------------------------------------------ POST

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        try:
            body = self._read_json()
            session = self.server.session
            if path == "/api/devices/refresh":
                return self._json({"devices": session.devices()})
            if path == "/api/connect":
                address = str(body.get("address") or "")
                if not address:
                    return self._error(HTTPStatus.BAD_REQUEST, "缺少设备地址")
                ok = session.connect(address)
                return self._json({"ok": ok, "state": session.state()})
            if path == "/api/disconnect":
                return self._json({"ok": session.disconnect(), "state": session.state()})
            if path == "/api/profile/save":
                store, errors = session.store.upsert(body.get("profile") or {})
                if errors:
                    return self._json({"ok": False, "errors": errors, "profiles": store}, HTTPStatus.BAD_REQUEST)
                return self._json({"ok": True, "profiles": store})
            if path == "/api/profile/select":
                store = session.store.select(str(body.get("id") or ""))
                return self._json({"ok": True, "profiles": store})
            if path == "/api/profile/create":
                store = session.store.create(str(body.get("name") or "新方案"))
                return self._json({"ok": True, "profiles": store})
            if path == "/api/profile/rename":
                store = session.store.rename(str(body.get("id") or ""), str(body.get("name") or ""))
                return self._json({"ok": True, "profiles": store})
            if path == "/api/profile/delete":
                store = session.store.delete(str(body.get("id") or ""))
                return self._json({"ok": True, "profiles": store})
            if path == "/api/run":
                items = body.get("items")
                if not isinstance(items, list) or not items:
                    profile = session.store.active_profile()
                    items = [
                        {"task_id": item["task_id"], "values": item.get("values") or {}}
                        for item in profile["tasks"]
                        if item.get("enabled")
                    ]
                ok, errors = session.start_queue(
                    items, continue_on_error=bool(body.get("continue_on_error", True))
                )
                if not ok:
                    return self._json({"ok": False, "errors": errors, "state": session.state()}, HTTPStatus.BAD_REQUEST)
                return self._json({"ok": True, "state": session.state()})
            if path == "/api/stop":
                return self._json({"ok": session.request_stop(), "state": session.state()})
            if path == "/api/click":
                try:
                    x = int(body.get("x", -1))
                    y = int(body.get("y", -1))
                except (TypeError, ValueError):
                    return self._error(HTTPStatus.BAD_REQUEST, "点击坐标无效")
                return self._json({"ok": session.click(x, y)})
            return self._error(HTTPStatus.NOT_FOUND, "未找到")
        except KeyError as exc:
            return self._error(HTTPStatus.BAD_REQUEST, str(exc))
        except ValueError as exc:
            return self._error(HTTPStatus.BAD_REQUEST, str(exc))
        except Exception as exc:  # noqa: BLE001
            return self._error(HTTPStatus.INTERNAL_SERVER_ERROR, str(exc))

    # ------------------------------------------------------------------ 工具

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        if length > MAX_BODY:
            raise ValueError("请求内容过大")
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("请求不是合法 JSON") from exc
        if not isinstance(data, dict):
            raise ValueError("请求必须是 JSON 对象")
        return data

    def _file(self, path: Path, mime: str) -> None:
        try:
            data = path.read_bytes()
        except OSError:
            return self._error(HTTPStatus.NOT_FOUND, "文件不存在")
        self._bytes(data, mime)

    def _bytes(self, data: bytes, mime: str) -> None:
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    @staticmethod
    def _query_fps(parsed) -> int | None:
        raw_fps = (parse_qs(parsed.query).get("fps") or [None])[0]
        if not raw_fps:
            return None
        try:
            return int(raw_fps)
        except (TypeError, ValueError):
            return None

    def _stream_mjpeg(self, fps: int | None) -> None:
        session = self.server.session
        if not session.connected:
            self.send_response(HTTPStatus.NO_CONTENT)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return
        stream = session.preview_jpeg_stream(fps)
        try:
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True
            for frame in stream:
                if not frame:
                    continue
                self.wfile.write(b"--frame\r\n")
                self.wfile.write(b"Content-Type: image/jpeg\r\n")
                self.wfile.write(f"Content-Length: {len(frame)}\r\n\r\n".encode("ascii"))
                self.wfile.write(frame)
                self.wfile.write(b"\r\n")
                self.wfile.flush()
        except OSError:
            # 浏览器关闭预览、切换页面或刷新时，关闭这条长连接。
            pass
        except Exception as exc:  # noqa: BLE001
            # 预览流已经开始后不能再往同一条连接写 JSON 错误响应。
            try:
                session.log("WARN", f"预览流中断：{exc}")
            except Exception:  # noqa: BLE001
                pass
        finally:
            try:
                stream.close()
            except Exception:  # noqa: BLE001
                pass

    def _json(self, payload: Any, status: int = HTTPStatus.OK) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _error(self, status: int, message: str) -> None:
        self._json({"ok": False, "error": message}, status)


def run_server(session: Session, host: str = "127.0.0.1", port: int = 8787) -> AppServer:
    server = AppServer((host, port), session)
    thread = threading.Thread(target=server.serve_forever, daemon=True, name="mjs-http")
    thread.start()
    return server
