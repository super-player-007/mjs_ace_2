"""进程内注册的自定义动作。

它们只做单件明确的事（启动、保存截图），不在回调里跑整条任务流程。
"""

from __future__ import annotations

import json
import time
from typing import Any, TYPE_CHECKING

from maa.custom_action import CustomAction

if TYPE_CHECKING:
    from .session import Session


def _params(argv: CustomAction.RunArg) -> dict[str, Any]:
    raw = getattr(argv, "custom_action_param", "") or ""
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}


def _wait_job(job: Any, timeout: float) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if job.done:
                return bool(job.succeeded)
        except Exception:  # noqa: BLE001
            return False
        time.sleep(0.05)
    return False


class LaunchGameAction(CustomAction):
    def __init__(self, session: "Session"):
        super().__init__()
        self.session = session

    def run(self, context, argv: CustomAction.RunArg) -> bool:
        params = _params(argv)
        package = str(params.get("package") or "com.ztgame.mjs")
        timeout = max(3.0, min(float(params.get("timeout") or 30), 120.0))
        self.session.log("INFO", f"[Launch] 启动 {package}")
        try:
            job = context.tasker.controller.post_start_app(package)
            if not _wait_job(job, 15.0):
                self.session.log("ERROR", "[Launch] 启动请求未成功返回")
                return False
        except Exception as exc:  # noqa: BLE001
            self.session.log("ERROR", f"[Launch] 启动请求异常：{exc}")
            return False

        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.session.stop_requested:
                self.session.log("WARN", "[Launch] 收到停止请求，结束等待")
                return False
            try:
                job = context.tasker.controller.post_screencap()
                if _wait_job(job, 3.0):
                    image = job.get()
                    if image is not None and getattr(image, "size", 0):
                        try:
                            std = float(image.std())
                        except Exception:  # noqa: BLE001
                            std = 0.0
                        if std > 2.0:
                            self.session.log("OK", "[Launch] 画面已出现")
                            return True
            except Exception as exc:  # noqa: BLE001
                self.session.log("WARN", f"[Launch] 等待画面时截图失败：{exc}")
            time.sleep(0.35)
        self.session.log("ERROR", "[Launch] 等待游戏画面超时")
        return False


class CaptureAction(CustomAction):
    def __init__(self, session: "Session"):
        super().__init__()
        self.session = session

    def run(self, context, argv: CustomAction.RunArg) -> bool:
        params = _params(argv)
        reason = str(params.get("reason") or "capture")
        try:
            job = context.tasker.controller.post_screencap()
            if not _wait_job(job, 8.0):
                self.session.log("ERROR", "[Capture] 截图失败")
                return False
            image = job.get()
            path = self.session.save_image(image, reason)
            if path is None:
                self.session.log("ERROR", "[Capture] 截图为空或保存失败")
                return False
            self.session.log("OK", f"[Capture] 已保存 {path.name}")
            return True
        except Exception as exc:  # noqa: BLE001
            self.session.log("ERROR", f"[Capture] 截图异常：{exc}")
            return False
