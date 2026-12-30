"""龚行天罚 / 虎牢关任务定义。"""

from __future__ import annotations

from typing import Any

from ..config import Option, TaskSpec
from ..graph import Flow, custom_action, custom_recognition
from .daily import REFRESH_CHOICES

GONGXING_OPTIONS = (
    Option("auto_loop", "自动循环", "switch", True, "开启后每轮局数完成后自动开始下一轮，直到手动停止；关闭则打完设定局数后结束。"),
    Option("runs", "运行次数", "number", 1, "每轮连续挑战多少把；自动循环开启时完成一轮后重新计数。", minimum=1, maximum=50),
    Option(
        "point_slot",
        "亲率分配",
        "select",
        "全部",
        "「全部」按旧版面板位置：中间给二号位人机、右边给三号位人机、左边自己；"
        "选单座时只点对应的一张卡。",
        choices=(
            ("全部", "全部（自己 + 两个人机）"),
            ("1号位", "只给 1 号位"),
            ("2号位", "只给 2 号位"),
            ("3号位", "只给 3 号位"),
        ),
    ),
    Option(
        "daily_refresh",
        "自动领取并刷新日常任务",
        "switch",
        True,
        "每轮任务第一次进入战斗时打开任务面板，先领取奖励，再按下方筛选刷新任务。",
    ),
    Option(
        "refresh_skips",
        "刷新掉的日常任务",
        "multiselect",
        ["打出8张闪", "打出4张桃"],
        help="识别为模糊匹配；勾选的任务在刷新时直接换掉。",
        choices=tuple((name, name) for name in REFRESH_CHOICES),
    ),
    Option("red_packet", "自动抢红包", "switch", True, "尚未接入，当前不会自动抢红包。"),
    Option(
        "surrender_timeout",
        "战斗超时投降（秒）",
        "number",
        300,
        "超过这个时间战斗仍未结束就投降；0 表示不启用。",
        minimum=0,
        maximum=3600,
    ),
)


def build_gongxing(_values: dict[str, Any]):
    flow = Flow("gongxing")
    loop_node = flow.key("loop")
    done_node = flow.key("done")
    flow.add(
        "loop",
        label="龚行天罚自动流程",
        action=custom_action("mjs.gongxing_step"),
        next=[done_node, loop_node],
        timeout=30_000,
    )
    flow.add(
        "done",
        label="结束龚行天罚",
        recognition=custom_recognition("mjs.odyssey_done"),
        action={"type": "StopTask"},
        timeout=2_000,
    )
    return flow.build()


GONGXING = TaskSpec(
    id="gongxing",
    name="龚行天罚/虎牢关",
    description=(
        "在创建好的房间开始页使用；需要先点右上角「灵智」加两个人机、给人机加宠物，并放好亲率值。"
        "流程按旧版：开始 → 亲率武将面板 → 中间给二号位人机、右边给三号位人机、左边自己 → 确认。"
        "当前接管战斗托管、超时投降、每轮首次战斗的日常任务领取/刷新和结算；默认自动循环，抢红包待接入。"
    ),
    options=GONGXING_OPTIONS,
    build=build_gongxing,
    ready=True,
)
