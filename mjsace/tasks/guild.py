"""公会战速刷、跟车任务定义。"""

from __future__ import annotations

from typing import Any

from ..config import Option, TaskSpec
from ..graph import Flow, custom_action, custom_recognition

PET_NAMES = (
    "狗卡",
    "白泽",
    "年年",
    "九尾",
    "混沌",
    "麒麟",
    "青鸾",
    "饕餮",
    "傀儡子",
    "鲲鹏",
    "相柳",
    "玉兔",
    "帝江",
    "乌角鲨",
    "朏朏",
    "卡卡",
    "乌骓",
    "憨批",
    "赤兔",
    "来来",
    "穷奇",
)

GUILD_RUSH_OPTIONS = (
    Option("auto_loop", "自动循环", "switch", True, "开启后每轮攻城次数完成后自动开始下一轮，直到手动停止；关闭则达到次数后结束。"),
    Option("attack_count", "自动攻城次数", "number", 3, "每轮自动攻城次数；自动循环开启时完成一轮后重新计数。", minimum=1, maximum=50),
    Option("refresh_count", "刷新城池次数", "number", 1, "最多刷新多少次城池；0 表示不刷新。", minimum=0, maximum=50),
    Option("skip_generals", "屏蔽武将", "text", "", "英文逗号分隔，可留空。", multiline=True),
    Option("skip_players", "屏蔽守方玩家", "text", "", "英文逗号分隔，可留空。", multiline=True),
    Option(
        "skip_combos",
        "屏蔽组合将",
        "text",
        "",
        "分号分隔组合，逗号分隔成员；例如 张飞,曹植;陈宫,吕布。",
        multiline=True,
    ),
    Option("room_password", "房间密码", "text", "", "只保存在本机配置里，不写入运行日志。", secret=True),
    Option("double_rations", "加倍粮草消耗", "switch", True),
    Option("rush_style", "跑路流打法", "switch", False, "使用霍光跑路；低配设备可能失败，需要人看着。"),
    Option("slot2_yanshi", "二号位使用偃师", "switch", False),
    Option("pet2_enabled", "设置二号位宠物", "switch", True),
    Option(
        "pet2_name",
        "二号位宠物",
        "select",
        "混沌",
        choices=tuple((name, name) for name in PET_NAMES),
    ),
    Option("pet2_nickname", "二号位宠物昵称", "text", "", "玩家改过宠物名字时填写。"),
    Option("pet3_enabled", "设置三号位宠物", "switch", True),
    Option(
        "pet3_name",
        "三号位宠物",
        "select",
        "相柳",
        choices=tuple((name, name) for name in PET_NAMES),
    ),
    Option("pet3_nickname", "三号位宠物昵称", "text", "", "玩家改过宠物名字时填写。"),
    Option("switch_to_odyssey", "22:50 转千里走单骑", "switch", False),
    Option("switch_time", "切换时间", "text", "22:50", "24 小时制 HH:MM，只在安全的流程边界切换。"),
)

GUILD_FOLLOW_OPTIONS = (
    Option("point2", "二号位点将", "switch", False, "二号位由脚本选将；一号位放亲率武将。"),
    Option("point3", "三号位点将", "switch", False, "三号位由脚本选将；一号位放亲率武将。"),
)

def build_guild_rush(_values: dict[str, Any]):
    flow = Flow("guild_rush")
    loop_node = flow.key("loop")
    done_node = flow.key("done")
    flow.add(
        "loop",
        label="公会战速刷自动流程",
        action=custom_action("mjs.guild_rush_step"),
        next=[done_node, loop_node],
        timeout=30_000,
    )
    flow.add(
        "done",
        label="结束公会战速刷",
        recognition=custom_recognition("mjs.odyssey_done"),
        action={"type": "StopTask"},
        timeout=2_000,
    )
    return flow.build()


GUILD_RUSH = TaskSpec(
    id="guild_rush",
    name="公会战速刷",
    description=(
        "在公会战房间或选择城池页面使用；当前已接入换城、出征、亲率确认、"
        "战斗托管、结算、取消分配赤玉，默认自动循环。建房、添加灵智、宠物、"
        "屏蔽规则与 22:50 转千里仍在接入中。"
    ),
    options=GUILD_RUSH_OPTIONS,
    build=build_guild_rush,
    ready=True,
)

def build_guild_follow(_values: dict[str, Any]):
    flow = Flow("guild_follow")
    loop_node = flow.key("loop")
    done_node = flow.key("done")
    flow.add(
        "loop",
        label="公会战跟车自动流程",
        action=custom_action("mjs.guild_follow_step"),
        next=[done_node, loop_node],
        timeout=30_000,
    )
    flow.add(
        "done",
        label="结束公会战跟车",
        recognition=custom_recognition("mjs.odyssey_done"),
        action={"type": "StopTask"},
        timeout=2_000,
    )
    return flow.build()


GUILD_FOLLOW = TaskSpec(
    id="guild_follow",
    name="公会战跟车",
    description=(
        "在公会战房间准备页使用；按旧版逻辑自动准备、选将/二三位点将、战斗托管与攻守胜负结算。"
        "代码已接入，需在公会战开放时段做实机验收。"
    ),
    options=GUILD_FOLLOW_OPTIONS,
    build=build_guild_follow,
    ready=True,
)
