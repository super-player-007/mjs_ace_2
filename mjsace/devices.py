"""模拟器/设备发现。

使用 MaaToolkit 查找设备，并把框架需要的截图/输入方式参数完整保留下来。
这些参数决定了能不能走原生通道；不能只拿 adb 路径和地址，否则会退回慢通道。
"""

from __future__ import annotations

import re
import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .paths import data_root

_INIT_LOCK = threading.Lock()
_INITIALIZED = False
_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_SIZE_RE = re.compile(r"Physical size:\s*(\d+)x(\d+)")


@dataclass
class DeviceInfo:
    name: str
    adb_path: str
    address: str
    screencap_methods: int
    input_methods: int
    config: dict[str, Any]
    width: int = 0
    height: int = 0

    @property
    def resolution(self) -> str:
        return f"{self.width}x{self.height}" if self.width and self.height else ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "address": self.address,
            "adb_path": self.adb_path,
            "resolution": self.resolution,
            "width": self.width,
            "height": self.height,
        }


def ensure_toolkit() -> None:
    global _INITIALIZED
    with _INIT_LOCK:
        if _INITIALIZED:
            return
        from maa.toolkit import Toolkit

        Toolkit.init_option(data_root() / "maatoolkit")
        _INITIALIZED = True


def _probe_resolution(adb: str, address: str) -> tuple[int, int]:
    try:
        proc = subprocess.run(
            [adb, "-s", address, "shell", "wm", "size"],
            capture_output=True,
            timeout=4,
            creationflags=_CREATE_NO_WINDOW,
        )
        text = (proc.stdout or b"").decode("utf-8", "ignore")
        match = _SIZE_RE.search(text)
        if match:
            return int(match.group(1)), int(match.group(2))
    except (OSError, subprocess.TimeoutExpired):
        pass
    return 0, 0


def list_devices() -> list[dict[str, Any]]:
    ensure_toolkit()
    from maa.toolkit import Toolkit

    devices: list[DeviceInfo] = []
    for item in Toolkit.find_adb_devices():
        width, height = _probe_resolution(str(item.adb_path), item.address)
        devices.append(
            DeviceInfo(
                name=str(item.name),
                adb_path=str(item.adb_path),
                address=str(item.address),
                screencap_methods=int(item.screencap_methods),
                input_methods=int(item.input_methods),
                config=dict(item.config or {}),
                width=width,
                height=height,
            )
        )
    return [device.as_dict() for device in devices]


def find_device(address: str) -> DeviceInfo | None:
    """重新探测并按地址取回完整参数，不信任界面传来的 config。"""
    ensure_toolkit()
    from maa.toolkit import Toolkit

    for item in Toolkit.find_adb_devices():
        if str(item.address) == address:
            width, height = _probe_resolution(str(item.adb_path), item.address)
            return DeviceInfo(
                name=str(item.name),
                adb_path=str(item.adb_path),
                address=str(item.address),
                screencap_methods=int(item.screencap_methods),
                input_methods=int(item.input_methods),
                config=dict(item.config or {}),
                width=width,
                height=height,
            )
    return None
