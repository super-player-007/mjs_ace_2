"""邙山破阵任务定义。"""

from __future__ import annotations

from typing import Any

from ..config import Option, TaskSpec
from ..graph import Flow, custom_action, custom_recognition

MANGSHAN_OPTIONS = (
    Option("auto_loop", "自动循环", "switch", True, "开启后每局返回房间自动开始下一局，直到手动停止；关闭则完成一局后结束。"),
    Option(
        "difficulty",
        "房间难度",
        "select",
        "挑战",
        "创建房间时点击左栏对应难度。",
        choices=(("普通", "普通"), ("挑战", "挑战"), ("极限", "极限")),
    ),
    Option("ai_pet", "人机队友宠物", "text", "乌角鲨", "按这个名字在「选择伙伴」列表中查找并选择；用户填什么就选什么。"),
    Option(
        "battle_choice",
        "驰援选择",
        "select",
        "驰突金墉",
        "出现「是否驰援金墉城」时点击的选项。",
        choices=(("驰突金墉", "驰突金墉"), ("决胜邙山", "决胜邙山")),
    ),
)


def build_mangshan(_values: dict[str, Any]):
    flow = Flow("mangshan")
    loop_node = flow.key("loop")
    done_node = flow.key("done")
    flow.add(
        "loop",
        label="邙山破阵自动流程",
        action=custom_action("mjs.mangshan_step"),
        next=[done_node, loop_node],
        timeout=30_000,
    )
    flow.add(
        "done",
        label="结束邙山破阵",
        recognition=custom_recognition("mjs.odyssey_done"),
        action={"type": "StopTask"},
        timeout=2_000,
    )
    return flow.build()


MANGSHAN = TaskSpec(
    id="mangshan",
    name="邙山破阵",
    description=(
        "从游戏战役页的「邙山破阵」进入，创建挑战/普通/极限房间，"
        "点击灵智添加人机队友，按配置给队友选择宠物后开始；"
        "选将时点击亲率武将，中间卡推荐给队友、左边卡给自己并确认；"
        "战斗自动托管，出现「是否驰援金墉城」时按配置选择驰突金墉或决胜邙山；"
        "默认返回房间后自动开始下一局。"
    ),
    options=MANGSHAN_OPTIONS,
    build=build_mangshan,
    ready=True,
)
