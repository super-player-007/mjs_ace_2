"""千里走单骑任务定义。表单先固定下来，流程在后续阶段接入。"""

from __future__ import annotations

from typing import Any

from ..config import Option, TaskSpec
from ..graph import Flow, custom_action, custom_recognition
from .daily import REFRESH_CHOICES

GIFT_LIST_HELP = "英文逗号分隔，只写武将名；留空表示不启用这一组。"


def _gift_option(key: str, label: str, default: str, help: str = GIFT_LIST_HELP) -> Option:
    return Option(key, label, "text", default, help, multiline=True)


ODYSSEY_OPTIONS = (
    _gift_option(
        "cat1_list",
        "优先信物",
        "吕布,张春华,马超,关羽,荀彧,王异,贾诩,司马懿,左慈,张角,章邯,龙且,赵云",
    ),
    _gift_option(
        "cat2_list",
        "优先驰援",
        "龙且,刘禅,曹丕,曹不,萧何,马超,范增,八子,卫子夫,王异,周勃,虞姬,樊哙,陈平,董卓,张梁,张骞",
    ),
    _gift_option(
        "cat3_list",
        "优先资助",
        "司马懿,鲁肃,孙尚香,袁术,阿娇,姜维,刘禅,樊哙,子婴,扶苏,夏侯惇,信陵君,张春华,曹植,步练师,华佗,吕雉,左慈,郭嘉,钟离眜,吕布,小乔",
    ),
    _gift_option("cat4_list", "屏蔽信物", ""),
    _gift_option("cat5_list", "屏蔽驰援", "武猛,陈胜,刘季"),
    _gift_option("cat6_list", "屏蔽资助", "公瑾,仲谋,伯符,李广"),
    Option(
        "pick_general",
        "出战选将",
        "text",
        "吕布",
        "默认吕布（速度快）；填入的武将需要在选将第一页，生僻字复杂字可少写，不需要打全。",
    ),
    Option(
        "fight_shichangshi",
        "十常侍战斗拿取账簿",
        "switch",
        True,
        "遇到十常侍时按源码走「十常侍的蛊惑战斗」；关闭则改为选择蛊惑事件选项。",
    ),
    Option(
        "fallback_priority",
        "兜底奖励优先级",
        "text",
        "资助,驰援,并肩作战,武将牌",
        "英文逗号分隔，越靠前越优先。",
    ),
    Option(
        "auto_buy",
        "自动购买行囊",
        "switch",
        True,
        "每个商店里自动购买一次行囊；按源码，出现吕布信物时也会购买。",
    ),
    Option(
        "collect_pairs",
        "记录赠礼名/字对照",
        "switch",
        True,
        "把选择列表显示的名字和详情页标题记到本次数据目录，便于后续维护名单。",
    ),
    Option(
        "daily_refresh",
        "自动领取并刷新日常任务",
        "switch",
        False,
        "每局千里第一次进入战斗时打开任务面板，领取奖励，再按下方筛选刷新任务。",
    ),
    Option(
        "refresh_skips",
        "刷新掉的日常任务",
        "multiselect",
        ["打出8张闪", "打出4张桃"],
        help="勾选的任务在刷新时直接换掉。",
        choices=tuple((name, name) for name in REFRESH_CHOICES),
    ),
    Option("auto_loop", "自动循环", "switch", True, "开启后达到层数上限仍继续当前千里挑战，直到手动停止；关闭则达到层数后结束。"),
    Option("max_levels", "限制层数", "number", 200, "自动循环关闭时，达到层数后停止；每局回到主页会自动开始下一局。", minimum=1, maximum=500),
)


def build_odyssey(_values: dict[str, Any]):
    flow = Flow("odyssey")
    loop_node = flow.key("loop")
    done_node = flow.key("done")
    flow.add(
        "loop",
        label="千里走单骑自动流程",
        action=custom_action("mjs.odyssey_step"),
        next=[done_node, loop_node],
        timeout=30_000,
    )
    flow.add(
        "done",
        label="结束千里挑战",
        recognition=custom_recognition("mjs.odyssey_done"),
        action={"type": "StopTask"},
        timeout=2_000,
    )
    return flow.build()


ODYSSEY = TaskSpec(
    id="odyssey",
    name="千里走单骑",
    description=(
        "可以从游戏主页点击「战役」→「千里单骑」进入模式主页；在千里单骑主页点击「继续挑战」进入一个已存在的挑战，"
        "如果没有继续挑战，则按旧版千里开局流程点击选择武将入口，"
        "搜索并选择「出战选将」中的武将，关闭选将面板后点击开始挑战。自动处理地图上的战斗、休息、事件、"
        "狗卡、朏朏、左慈、十常侍、诸葛亮、福袋，以及吕不韦/巴清商店节点（行囊、吕布信物）；"
        "赠礼名单与奖励、战斗托管和结算；每局回到主页后按源码自动开始下一局，直到达到限制层数或手动停止；不设总时长上限。"
    ),
    options=ODYSSEY_OPTIONS,
    build=build_odyssey,
    ready=True,
)
