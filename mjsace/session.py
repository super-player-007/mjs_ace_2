"""一次应用会话：设备连接、任务队列、运行状态和日志。

线程模型：
* 界面线程只改状态、记日志、发停止请求；
* 任务线程顺序执行队列，所有 MaaFramework 任务调用都在这个线程发起；
* 自定义动作只做单件操作，通过 Session 记录日志和保存图片。
"""

from __future__ import annotations

import io
import json
import threading
import time
import traceback
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

import numpy as np

from .actions import CaptureAction, LaunchGameAction
from .devices import DeviceInfo, find_device, list_devices
from .imaging import encode_png
from .paths import RESOURCES, data_root, ensure_dirs
from .profiles import ProfileStore
from .tasks import TASKS, get_task


@dataclass
class LogLine:
    seq: int
    ts: float
    level: str
    text: str

    def as_dict(self) -> dict[str, Any]:
        return {"seq": self.seq, "ts": self.ts, "level": self.level, "text": self.text}


def _wait_job(job: Any, timeout: float) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if job.done:
                return bool(job.succeeded)
        except Exception:  # noqa: BLE001
            return False
        time.sleep(0.03)
    return False


class Session:
    def __init__(self, store: ProfileStore | None = None):
        ensure_dirs()
        self.root = data_root()
        self.store = store or ProfileStore(self.root / "profiles.json")
        self.store.load()

        self._lock = threading.RLock()
        self._log_lock = threading.Lock()
        self._preview_cond = threading.Condition()
        self._preview_thread: threading.Thread | None = None
        self._preview_bytes = b""
        self._preview_at = 0.0
        self._preview_requested_at = 0.0
        self._preview_fps = 5
        self._preview_sample: bytes | None = None
        self._preview_was_running = False
        self.preview_controller: Any = None
        self._preview_controller_tried_at = 0.0
        self._preview_stream_cond = threading.Condition()
        self._preview_capture_thread: threading.Thread | None = None
        self._preview_encode_thread: threading.Thread | None = None
        self._preview_raw: np.ndarray | None = None
        self._preview_raw_seq = 0
        self._preview_jpeg = b""
        self._preview_jpeg_seq = 0
        self._preview_stream_clients = 0
        self._preview_stream_fps = 30
        self._preview_stream_last = 0.0
        self._file_lock = threading.Lock()
        self._lines: deque[LogLine] = deque(maxlen=4000)
        self._seq = 0
        self._log_path: Path | None = None

        self.connecting = False
        self.connected = False
        self.running = False
        self.stopping = False
        self._stop_event = threading.Event()

        self.device: DeviceInfo | None = None
        self.resolution = ""
        self.resource: Any = None
        self.controller: Any = None
        self.tasker: Any = None
        self._sink: Any = None

        self.current_task_id = ""
        self.current_task_name = ""
        self.current_node = ""
        self._node_labels: dict[str, str] = {}
        self._run_dir: Path | None = None
        self._queue: list[dict[str, Any]] = []
        self._continue_on_error = True
        self._active_index: int | None = None
        self.last_error = ""
        self._connect_thread: threading.Thread | None = None
        self.run_data: dict[str, Any] = {}

    # ------------------------------------------------------------------ 日志

    def log(self, level: str, text: str) -> None:
        level = str(level or "INFO").upper()
        with self._log_lock:
            self._seq += 1
            line = LogLine(self._seq, time.time(), level, text)
            self._lines.append(line)
        if self._log_path is not None:
            try:
                stamp = datetime.now().strftime("%H:%M:%S")
                with self._file_lock, self._log_path.open("a", encoding="utf-8") as handle:
                    handle.write(f"[{stamp}] [{level}] {text}\n")
            except OSError:
                pass

    def logs_since(self, seq: int = 0) -> tuple[list[dict[str, Any]], int]:
        with self._log_lock:
            items = [line.as_dict() for line in self._lines if line.seq > int(seq or 0)]
            return items, self._seq

    # ------------------------------------------------------------------ 属性

    @property
    def stop_requested(self) -> bool:
        return self._stop_event.is_set()

    # ------------------------------------------------------------------ 设备

    def devices(self) -> list[dict[str, Any]]:
        try:
            return list_devices()
        except Exception as exc:  # noqa: BLE001
            self.log("ERROR", f"探测模拟器失败：{exc}")
            return []

    def connect(self, address: str) -> bool:
        with self._lock:
            if self.running:
                self.log("WARN", "任务运行中，不能切换设备")
                return False
            if self.connecting or self.connected:
                self.log("WARN", "已在连接或已连接，忽略重复连接")
                return False
            self.connecting = True
            self.last_error = ""
        self._connect_thread = threading.Thread(
            target=self._connect_worker, args=(address,), daemon=True, name="mjs-connect"
        )
        self._connect_thread.start()
        return True

    def _connect_worker(self, address: str) -> None:
        ok = False
        try:
            self._configure_framework()
            info = find_device(address)
            if info is None:
                raise RuntimeError("找不到这台设备，请刷新设备列表后重试")
            self.log("INFO", f"连接设备：{info.name} @ {info.address}")
            resource = self._load_resource()
            controller, resolution = self._connect_controller(info)
            if controller is None:
                raise RuntimeError("ADB 连接失败，模拟器是否已启动或被其他程序占用？")
            tasker = self._bind_tasker(resource, controller)
            with self._lock:
                self.device = info
                self.resolution = resolution
                self.resource = resource
                self.controller = controller
                self.tasker = tasker
                self.connected = True
                self.connecting = False
                self.last_error = ""
            self.log("OK", f"连接成功，画面 {resolution}，可以开始任务")
            with self._preview_cond:
                self._preview_bytes = b""
                self._preview_at = 0.0
                self._preview_sample = None
                self._preview_was_running = False
            ok = True
        except Exception as exc:  # noqa: BLE001
            self.last_error = str(exc)
            self.log("ERROR", f"连接失败：{exc}")
            with self._lock:
                self.connecting = False
                self._cleanup()
        finally:
            if not ok:
                with self._lock:
                    self.connecting = False

    def _configure_framework(self) -> None:
        from maa.define import LoggingLevelEnum
        from maa.tasker import Tasker
        from .devices import ensure_toolkit

        ensure_toolkit()
        log_dir = self.root / "logs" / "framework"
        log_dir.mkdir(parents=True, exist_ok=True)
        Tasker.set_log_dir(log_dir)
        Tasker.set_stdout_level(LoggingLevelEnum.Error)
        Tasker.set_debug_mode(True)

    def _load_resource(self) -> Any:
        from maa.resource import Resource

        resource = Resource()
        self.log("INFO", "加载资源与 OCR 模型")
        job = resource.post_bundle(RESOURCES)
        if not _wait_job(job, 30):
            raise RuntimeError("资源加载失败（检查 resources/ 下的模型与资源文件）")
        resource.register_custom_action("mjs.launch", LaunchGameAction(self))
        resource.register_custom_action("mjs.capture", CaptureAction(self))
        self._register_extra_hooks(resource)
        self.log("OK", "资源加载完成")
        return resource

    def _register_extra_hooks(self, resource: Any) -> None:
        from .gongxing_engine import GongxingStepAction
        from .guild_follow_engine import GuildFollowStepAction
        from .guild_rush_engine import GuildRushStepAction
        from .mangshan_engine import MangshanStepAction
        from .odyssey_engine import OdysseyDoneRecognition, OdysseyStepAction
        from .recognitions import QuizAnswerRecognition

        resource.register_custom_recognition("mjs.quiz_answer", QuizAnswerRecognition(self))
        resource.register_custom_action("mjs.odyssey_step", OdysseyStepAction(self))
        resource.register_custom_action("mjs.gongxing_step", GongxingStepAction(self))
        resource.register_custom_action("mjs.mangshan_step", MangshanStepAction(self))
        resource.register_custom_action("mjs.guild_follow_step", GuildFollowStepAction(self))
        resource.register_custom_action("mjs.guild_rush_step", GuildRushStepAction(self))
        resource.register_custom_recognition("mjs.odyssey_done", OdysseyDoneRecognition(self))

    def _make_controller(self, info: DeviceInfo, *, native: bool, short_side: int = 720) -> Any:
        from maa.controller import AdbController
        from maa.define import MaaAdbInputMethodEnum, MaaAdbScreencapMethodEnum

        if native and info.screencap_methods:
            screencap = int(info.screencap_methods)
            input_methods = int(info.input_methods or MaaAdbInputMethodEnum.Default)
            config = dict(info.config or {})
        else:
            screencap = int(MaaAdbScreencapMethodEnum.Default)
            input_methods = int(MaaAdbInputMethodEnum.Default)
            config = {}
        controller = AdbController(
            info.adb_path, info.address, screencap, input_methods, config
        )
        controller.set_screenshot_target_short_side(int(short_side))
        return controller

    def _connect_controller(self, info: DeviceInfo) -> tuple[Any | None, str]:
        methods = [(True, "原生通道"), (False, "通用通道")]
        if not info.screencap_methods:
            methods = [(False, "通用通道")]
        for native, label in methods:
            controller = self._make_controller(info, native=native)
            self.log("INFO", f"尝试连接（{label}）")
            try:
                job = controller.post_connection()
                if not _wait_job(job, 25) or not controller.connected:
                    self.log("WARN", f"{label}连接超时或失败")
                    continue
                image = self._screencap(controller)
                if image is None:
                    self.log("WARN", f"{label}已连接但拿不到画面")
                    continue
                height, width = image.shape[:2]
                ratio = width / max(1, height)
                if abs(ratio - 16 / 9) > 0.03:
                    self.log(
                        "ERROR",
                        f"设备画面比例 {width}x{height} 不是 16:9，识别坐标会偏移；请在模拟器里改成 1600x900 或 1920x1080",
                    )
                    return None, ""
                return controller, f"{width}x{height}"
            except Exception as exc:  # noqa: BLE001
                self.log("WARN", f"{label}连接异常：{exc}")
        return None, ""

    def _bind_tasker(self, resource: Any, controller: Any) -> Any:
        from maa.tasker import Tasker, TaskerEventSink

        tasker = Tasker()
        if not tasker.bind(resource, controller):
            raise RuntimeError("Tasker 绑定资源/控制器失败")

        class Sink(TaskerEventSink):
            def __init__(self, session: "Session"):
                super().__init__()
                self.session = session

            def on_raw_notification(self, _tasker, msg: str, details: dict[str, Any]) -> None:
                try:
                    self.session._on_event(msg, details or {})
                except Exception:  # noqa: BLE001
                    pass

        sink = Sink(self)
        tasker.add_sink(sink)
        self._sink = sink
        return tasker

    def _cleanup(self) -> None:
        self._sink = None
        self.tasker = None
        self.controller = None
        self.preview_controller = None
        self.resource = None
        self.device = None
        self.resolution = ""
        self.connected = False
        self.connecting = False

    def disconnect(self) -> bool:
        with self._lock:
            if self.running:
                self.log("WARN", "任务运行中，请先停止任务")
                return False
            self._cleanup()
        self.log("INFO", "已断开设备")
        return True

    # ------------------------------------------------------------------ 画面

    @staticmethod
    def _screencap(controller: Any) -> np.ndarray | None:
        try:
            job = controller.post_screencap()
            if not _wait_job(job, 8):
                return None
            image = job.get()
            if image is None or not getattr(image, "size", 0):
                return None
            return image
        except Exception:  # noqa: BLE001
            return None

    def screenshot(self) -> np.ndarray | None:
        with self._lock:
            controller = self.controller
        if controller is None:
            return None
        return self._screencap(controller)

    @staticmethod
    def _preview_sample_of(image: np.ndarray | None) -> bytes | None:
        if image is None or not getattr(image, "size", 0):
            return None
        try:
            return image[::16, ::16].tobytes()
        except Exception:  # noqa: BLE001
            return None

    def _preview_image(self) -> np.ndarray | None:
        """原代码的截图：任务运行时优先复用 tasker 的最新缓存帧。"""
        with self._lock:
            controller = self.controller
            running = self.running
        if controller is None:
            return None
        if running:
            try:
                cached = controller.cached_image
            except Exception:  # noqa: BLE001
                cached = None
            sample = self._preview_sample_of(cached)
            if sample is not None and sample != self._preview_sample:
                self._preview_sample = sample
                return cached
        image = self._screencap(controller)
        if image is not None:
            sample = self._preview_sample_of(image)
            if sample is not None:
                self._preview_sample = sample
        return image

    @staticmethod
    def _preview_png_bytes(image: np.ndarray) -> bytes:
        height, width = image.shape[:2]
        if width > 640:
            step = max(1, width // 640)
            image = image[::step, ::step]
        return encode_png(image)

    def _preview_worker_loop(self) -> None:
        while True:
            with self._lock:
                controller = self.controller
                connected = self.connected
                running = self.running
            if controller is None or not connected:
                time.sleep(0.2)
                continue
            if running != self._preview_was_running:
                if running:
                    # 任务刚启动时先显示任务自己缓存的画面，避免预览额外抢截图。
                    self._preview_sample = None
                self._preview_was_running = running
            with self._preview_cond:
                requested = self._preview_requested_at
                fps = self._preview_fps
            if time.time() - requested > 2.0:
                time.sleep(0.2)
                continue
            started = time.monotonic()
            image = self._preview_image()
            if image is not None:
                try:
                    data = self._preview_png_bytes(image)
                except Exception:  # noqa: BLE001
                    data = b""
                if data:
                    with self._preview_cond:
                        self._preview_bytes = data
                        self._preview_at = time.time()
                        self._preview_cond.notify_all()
            interval = 1.0 / max(2, min(15, int(fps or 5)))
            elapsed = time.monotonic() - started
            if elapsed < interval:
                time.sleep(interval - elapsed)

    def _start_preview_worker(self) -> None:
        if self._preview_thread is not None and self._preview_thread.is_alive():
            return
        thread = threading.Thread(
            target=self._preview_worker_loop, daemon=True, name="mjs-preview"
        )
        self._preview_thread = thread
        thread.start()

    def preview_png(self, fps: int | None = None) -> bytes:
        if fps is not None:
            try:
                self._preview_fps = max(2, min(15, int(fps)))
            except (TypeError, ValueError):
                pass
        with self._lock:
            controller = self.controller
            connected = self.connected
        if controller is None or not connected:
            return b""
        with self._preview_cond:
            self._preview_requested_at = time.time()
            self._start_preview_worker()
            deadline = time.time() + 0.8
            while not self._preview_bytes and time.time() < deadline:
                self._preview_cond.wait(0.1)
            return self._preview_bytes

    # ------------------------------------------------------------------ 实时流

    @staticmethod
    def _preview_encode_jpeg(image: np.ndarray) -> bytes:
        from PIL import Image

        if image is None or not getattr(image, "size", 0):
            return b""
        pixels = image
        if pixels.ndim == 2:
            pixels = np.repeat(pixels[:, :, None], 3, axis=2)
        elif pixels.shape[2] == 4:
            pixels = pixels[:, :, :3]
        rgb = np.ascontiguousarray(pixels[:, :, ::-1])
        pil = Image.fromarray(rgb, "RGB")
        width, height = pil.size
        if width > 640:
            pil = pil.resize(
                (640, max(1, round(height * 640 / width))),
                Image.Resampling.BILINEAR,
            )
        buffer = io.BytesIO()
        pil.save(buffer, format="JPEG", quality=75, optimize=False)
        return buffer.getvalue()

    def _preview_capture_controller(self) -> Any | None:
        with self._lock:
            if not self.connected:
                return None
            preview = self.preview_controller
            info = self.device
        if preview is not None:
            try:
                if preview.connected:
                    return preview
            except Exception:  # noqa: BLE001
                pass
            with self._lock:
                if self.preview_controller is preview:
                    self.preview_controller = None
        now = time.time()
        with self._lock:
            if not self.connected or info is None:
                return None
            if now - self._preview_controller_tried_at < 5.0:
                return self.controller
            self._preview_controller_tried_at = now
        try:
            candidate = self._make_controller(info, native=True, short_side=360)
            job = candidate.post_connection()
            if _wait_job(job, 15) and candidate.connected:
                with self._lock:
                    if self.connected and self.device is info:
                        self.preview_controller = candidate
                        return candidate
        except Exception as exc:  # noqa: BLE001
            self.log("WARN", f"预览控制器连接失败，回退任务控制器：{exc}")
        # 独立控制器不可用时，预览退回到任务控制器，至少保证画面可用。
        with self._lock:
            return self.controller if self.connected else None

    def _preview_capture_loop(self) -> None:
        while True:
            with self._preview_stream_cond:
                active = (
                    self._preview_stream_clients > 0
                    or time.time() - self._preview_stream_last < 2.0
                )
                fps = self._preview_stream_fps
            if not active:
                time.sleep(0.2)
                continue
            controller = self._preview_capture_controller()
            if controller is None:
                time.sleep(0.2)
                continue
            started = time.monotonic()
            image = self._screencap(controller)
            if image is not None:
                with self._preview_stream_cond:
                    self._preview_raw = image
                    self._preview_raw_seq += 1
                    self._preview_stream_cond.notify_all()
            interval = 1.0 / max(2, min(60, int(fps or 30)))
            elapsed = time.monotonic() - started
            if elapsed < interval:
                time.sleep(interval - elapsed)

    def _preview_encode_loop(self) -> None:
        last_raw = 0
        while True:
            with self._preview_stream_cond:
                while self._preview_raw_seq <= last_raw:
                    self._preview_stream_cond.wait(0.5)
                image = self._preview_raw
                last_raw = self._preview_raw_seq
            if image is None:
                continue
            try:
                frame = self._preview_encode_jpeg(image)
            except Exception:  # noqa: BLE001
                frame = b""
            if frame:
                with self._preview_stream_cond:
                    self._preview_jpeg = frame
                    self._preview_jpeg_seq += 1
                    self._preview_stream_cond.notify_all()

    def _start_preview_stream_workers(self) -> None:
        if self._preview_capture_thread is None or not self._preview_capture_thread.is_alive():
            capture = threading.Thread(
                target=self._preview_capture_loop,
                daemon=True,
                name="mjs-preview-capture",
            )
            self._preview_capture_thread = capture
            capture.start()
        if self._preview_encode_thread is None or not self._preview_encode_thread.is_alive():
            encode = threading.Thread(
                target=self._preview_encode_loop,
                daemon=True,
                name="mjs-preview-encode",
            )
            self._preview_encode_thread = encode
            encode.start()

    def preview_jpeg_stream(self, fps: int | None = None):
        if fps is not None:
            try:
                with self._preview_stream_cond:
                    self._preview_stream_fps = max(2, min(60, int(fps)))
            except (TypeError, ValueError):
                pass
        with self._preview_stream_cond:
            self._preview_stream_clients += 1
            self._preview_stream_last = time.time()
            self._start_preview_stream_workers()
            last_seq = self._preview_jpeg_seq
        try:
            while True:
                with self._preview_stream_cond:
                    while self._preview_jpeg_seq <= last_seq:
                        with self._lock:
                            connected = self.connected
                        if not connected:
                            return
                        self._preview_stream_last = time.time()
                        self._preview_stream_cond.wait(0.5)
                    frame = self._preview_jpeg
                    last_seq = self._preview_jpeg_seq
                    self._preview_stream_last = time.time()
                yield frame
        finally:
            with self._preview_stream_cond:
                self._preview_stream_clients = max(0, self._preview_stream_clients - 1)

    def save_image(self, image: np.ndarray | None, reason: str = "capture") -> Path | None:
        if image is None or not getattr(image, "size", 0):
            return None
        directory = self._run_dir if self._run_dir is not None else self.root / "captures"
        directory.mkdir(parents=True, exist_ok=True)
        safe = "".join(ch for ch in reason if ch.isalnum() or ch in ("_", "-"))[:40] or "capture"
        stamp = datetime.now().strftime("%H%M%S_%f")
        path = directory / f"{stamp}_{safe}.png"
        try:
            path.write_bytes(encode_png(image))
            return path
        except OSError:
            return None

    def save_current_screenshot(self, reason: str) -> Path | None:
        return self.save_image(self.screenshot(), reason)

    def click(self, x: int, y: int) -> bool:
        with self._lock:
            controller = self.controller
            running = self.running
        if controller is None or running:
            return False
        if not (0 <= x < 1280 and 0 <= y < 720):
            return False
        try:
            job = controller.post_click(int(x), int(y))
            return _wait_job(job, 5.0)
        except Exception:  # noqa: BLE001
            return False

    # ------------------------------------------------------------------ 事件

    def _on_event(self, msg: str, details: dict[str, Any]) -> None:
        if not (msg.startswith("Node.") or msg.startswith("Tasker.Task")):
            return
        name = str(details.get("name") or "")
        if msg.startswith("Node.") and msg.endswith(".Starting") and name:
            self.current_node = name
            label = self._node_labels.get(name, name)
            self.log("NODE", f"→ {label}")
        elif msg.startswith("Node.") and msg.endswith(".Failed") and name:
            label = self._node_labels.get(name, name)
            self.log("WARN", f"节点未命中或失败：{label}")

    # ------------------------------------------------------------------ 队列

    def start_queue(
        self, items: Iterable[dict[str, Any]], *, continue_on_error: bool = True
    ) -> tuple[bool, list[str]]:
        errors: list[str] = []
        jobs: list[dict[str, Any]] = []
        for item in items:
            task_id = str(item.get("task_id") or "")
            try:
                spec = get_task(task_id)
            except KeyError:
                errors.append(f"未知任务：{task_id or '（空）'}")
                continue
            values, value_errors = spec.normalize(item.get("values"))
            if value_errors:
                errors.extend(f"{spec.name}：{message}" for message in value_errors)
                continue
            if not spec.ready or spec.build is None:
                errors.append(f"{spec.name}：这个任务还在接入中，暂时不能运行")
                continue
            try:
                graph = spec.build(values)
                graph_errors = graph.validate()
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{spec.name}：生成流程失败（{exc}）")
                continue
            if graph_errors:
                errors.extend(f"{spec.name}：{message}" for message in graph_errors)
                continue
            jobs.append(
                {
                    "task_id": task_id,
                    "name": spec.name,
                    "values": values,
                    "graph": graph,
                    "state": "queued",
                    "error": "",
                    "started_at": 0.0,
                    "finished_at": 0.0,
                }
            )

        if errors:
            return False, errors
        if not jobs:
            return False, ["队列里没有可运行的任务"]
        with self._lock:
            if not self.connected:
                return False, ["设备还没有连接"]
            if self.running:
                return False, ["已经有一个任务队列在运行"]
            self._queue = jobs
            self._active_index = None
            self._continue_on_error = bool(continue_on_error)
            self.running = True
            self.stopping = False
            self.last_error = ""
            self._stop_event.clear()
            self.current_task_id = ""
            self.current_task_name = ""
            self.current_node = ""
        self.log("INFO", f"队列开始，共 {len(jobs)} 项")
        threading.Thread(target=self._run_worker, daemon=True, name="mjs-runner").start()
        return True, []

    def _new_run_dir(self, task_id: str) -> Path:
        base = self.root / "runs"
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        candidate = base / f"{stamp}-{task_id}"
        suffix = 1
        while candidate.exists():
            candidate = base / f"{stamp}-{task_id}-{suffix}"
            suffix += 1
        candidate.mkdir(parents=True, exist_ok=False)
        return candidate

    def _run_worker(self) -> None:
        try:
            total = len(self._queue)
            for index, job in enumerate(list(self._queue)):
                with self._lock:
                    self._active_index = index
                if self.stop_requested:
                    self._mark_job(index, "skipped", "已停止")
                    continue
                task_id = job["task_id"]
                spec = get_task(task_id)
                self._run_dir = self._new_run_dir(task_id)
                self._log_path = self._run_dir / "run.log"
                self._node_labels = dict(job["graph"].labels)
                self.run_data = {"task_id": task_id, "task_values": dict(job["values"])}
                with self._lock:
                    self.current_task_id = task_id
                    self.current_task_name = spec.name
                    self.current_node = ""
                self._write_run_config(job, spec)
                (self._run_dir / "pipeline.json").write_text(
                    json.dumps(job["graph"].nodes, ensure_ascii=False, indent=2), encoding="utf-8"
                )
                self.log("TASK", f"[{index + 1}/{total}] {spec.name}")
                self._safe_snapshot(f"before-{task_id}")

                started = time.time()
                self._set_job(index, state="running", started_at=started)
                success = False
                error = ""
                try:
                    tasker = self.tasker
                    if tasker is None:
                        raise RuntimeError("设备已断开")
                    task_job = tasker.post_task(job["graph"].entry, job["graph"].nodes)
                    stop_sent = False
                    while True:
                        if task_job.done:
                            break
                        if self.stop_requested and not stop_sent:
                            self.log("WARN", "收到停止请求，正在让框架停在安全边界")
                            try:
                                tasker.post_stop()
                            except Exception:  # noqa: BLE001
                                pass
                            stop_sent = True
                        time.sleep(0.05)

                    if self.stop_requested:
                        error = "用户停止"
                    elif not task_job.succeeded:
                        error = "任务流程失败（最后节点：" + (self._node_labels.get(self.current_node, self.current_node) or "未知") + "）"
                    else:
                        success = not self.stop_requested
                    if not success:
                        path = self.save_current_screenshot(f"failed-{task_id}")
                        if path:
                            self.log("INFO", f"失败画面：{path}")
                except Exception as exc:  # noqa: BLE001
                    error = f"运行异常：{exc}"
                    self.log("ERROR", traceback.format_exc().rstrip())
                finally:
                    finished = time.time()
                    state = "done" if success else ("stopped" if self.stop_requested else "failed")
                    if error:
                        self.last_error = error
                    self._set_job(index, state=state, error=error, finished_at=finished)
                    if success:
                        self.log("OK", f"{spec.name} 完成，用时 {finished - started:.1f}s")
                    else:
                        self.log("ERROR" if not self.stop_requested else "WARN", f"{spec.name} 结束：{error or '已停止'}")
                    with self._lock:
                        self.current_task_id = ""
                        self.current_task_name = ""
                        self.current_node = ""
                    self._log_path = None
                    self._run_dir = None
                if not success and not self._continue_on_error:
                    for rest in range(index + 1, total):
                        self._mark_job(rest, "skipped", "前一个任务失败")
                    break
        except Exception as exc:  # noqa: BLE001
            self.log("ERROR", f"队列线程异常：{exc}")
        finally:
            with self._lock:
                failures = sum(1 for item in self._queue if item["state"] == "failed")
                skipped = sum(1 for item in self._queue if item["state"] == "skipped")
                self.running = False
                self.stopping = False
                self._stop_event.clear()
                self.current_task_id = ""
                self.current_task_name = ""
                self.current_node = ""
            self.log("INFO", f"队列结束：失败 {failures}，跳过 {skipped}")

    def _write_run_config(self, job: dict[str, Any], spec: Any) -> None:
        if self._run_dir is None:
            return
        safe_values = {}
        for option in spec.options:
            value = job["values"].get(option.key)
            safe_values[option.key] = "***" if option.secret and value else value
        payload = {
            "task_id": job["task_id"],
            "task_name": job["name"],
            "started_at": datetime.now().isoformat(timespec="seconds"),
            "values": safe_values,
        }
        (self._run_dir / "config.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def _safe_snapshot(self, reason: str) -> None:
        try:
            self.save_current_screenshot(reason)
        except Exception:  # noqa: BLE001
            pass

    def _set_job(self, index: int, **fields: Any) -> None:
        with self._lock:
            if 0 <= index < len(self._queue):
                self._queue[index].update(fields)

    def _mark_job(self, index: int, state: str, error: str = "") -> None:
        self._set_job(index, state=state, error=error)

    def request_stop(self) -> bool:
        with self._lock:
            if not self.running:
                return False
            self.stopping = True
            self._stop_event.set()
        self.log("WARN", "收到停止请求")
        try:
            with self._lock:
                tasker = self.tasker
            if tasker is not None:
                tasker.post_stop()
        except Exception as exc:  # noqa: BLE001
            self.log("WARN", f"通知框架停止时出错：{exc}")
        return True

    # ------------------------------------------------------------------ 状态

    def public_queue(self) -> list[dict[str, Any]]:
        with self._lock:
            return [
                {
                    "index": index,
                    "task_id": item["task_id"],
                    "name": item["name"],
                    "state": item["state"],
                    "error": item["error"],
                    "started_at": item["started_at"],
                    "finished_at": item["finished_at"],
                }
                for index, item in enumerate(self._queue)
            ]

    def state(self) -> dict[str, Any]:
        with self._lock:
            return {
                "connecting": self.connecting,
                "connected": self.connected,
                "running": self.running,
                "stopping": self.stopping,
                "device": self.device.as_dict() if self.device else None,
                "resolution": self.resolution,
                "task_id": self.current_task_id,
                "task_name": self.current_task_name,
                "node": self.current_node,
                "node_label": self._node_labels.get(self.current_node, self.current_node),
                "queue": self.public_queue(),
                "continue_on_error": self._continue_on_error,
                "last_error": self.last_error,
                "log_seq": self._seq,
            }

    def bootstrap(self) -> dict[str, Any]:
        return {
            "tasks": [task.as_dict() for task in TASKS],
            "profiles": self.store.snapshot(),
            "state": self.state(),
            "devices": self.devices(),
        }
