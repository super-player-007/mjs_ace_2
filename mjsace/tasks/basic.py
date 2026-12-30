"""启动游戏和反馈截图：不依赖任何游戏模板。"""

from __future__ import annotations

import re
from typing import Any

from ..config import Option, TaskSpec
from ..graph import Flow, custom_action

PACKAGE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z][A-Za-z0-9_]*)+$")

LAUNCH_OPTIONS = (
    Option(
        "server",
        "区服",
        "select",
        "官服",
        "默认使用官方安装包；选「自定义」时使用下面的包名。",
        choices=(("官服", "官服"), ("b服", "b服"), ("4399服", "4399服"), ("自定义", "自定义")),
    ),
    Option(
        "package",
        "自定义包名",
        "text",
        "com.ztgame.mjs",
        "仅在选择「自定义」时生效。",
        placeholder="com.example.game",
    ),
)


def _validate_launch(values: dict[str, Any]) -> list[str]:
    if values["server"] == "自定义":
        package = values["package"]
        if not package:
            return ["使用自定义区服时必须填写包名"]
        if not PACKAGE_RE.match(package):
            return ["包名格式不正确，应类似 com.ztgame.mjs"]
    return []


SERVER_PACKAGES = {
    "官服": "com.ztgame.mjs",
    "b服": "com.ztgame.mjs.bilibili",
    "4399服": "com.ztgame.mjs.m4399",
}


def build_launch(values: dict[str, Any]):
    package = SERVER_PACKAGES.get(values["server"], values["package"])
    flow = Flow("launch")
    flow.add(
        "start",
        label="启动游戏并等待画面",
        action=custom_action("mjs.launch", {"package": package}),
        timeout=30_000,
    )
    return flow.build()


def build_screenshot(_values: dict[str, Any]):
    flow = Flow("screenshot")
    flow.add(
        "capture",
        label="保存当前画面",
        action=custom_action("mjs.capture", {"reason": "manual"}),
        timeout=30_000,
    )
    return flow.build()


LAUNCH = TaskSpec(
    id="launch",
    name="启动游戏",
    description="拉起游戏并等待稳定画面。安卓端使用 ADB 启动，不依赖旧项目的启动节点。",
    options=LAUNCH_OPTIONS,
    build=build_launch,
    validate=_validate_launch,
    ready=True,
)

SCREENSHOT = TaskSpec(
    id="screenshot",
    name="反馈截图",
    description="把当前画面保存到本次运行目录，运行失败时也会自动保存一张。",
    build=build_screenshot,
    ready=True,
)
