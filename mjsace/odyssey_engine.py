"""千里走单骑的屏幕决策引擎。

游戏模式本身是自动对战的；脚本要做的是在正确的时候推进界面：地图选点、
赠礼选择、事件选项、开始对局、开启托管、关闭奖励页。这里仍然通过
MaaFramework 的 pipeline 循环运行，但每次只做「看一次屏幕 -> 做一个动作」，
不把整条任务塞进一个长回调里。
"""

from __future__ import annotations

import json
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any, TYPE_CHECKING

from maa.custom_action import CustomAction
from maa.custom_recognition import CustomRecognition

from .vision import TextItem, ocr_items, template_boxes

if TYPE_CHECKING:
    from .session import Session

SCREEN = (0, 0, 1280, 720)
ENGINE_KEY = "step_engine"
GENERAL_LIST_ROI = (127, 495, 1035, 79)
# 千里新开局：按旧版 Odyssey/千里开局.json 的顺序打开选将、搜索并确认武将。
ODYSSEY_START_CARD_BOX = [1056, 340, 107, 115]
ODYSSEY_START_BUTTON_ROI = (1000, 540, 240, 100)
ODYSSEY_SEARCH_BOX_ROI = (900, 450, 160, 80)
ODYSSEY_SEARCH_BUTTON_ROI = (1100, 450, 150, 80)
ODYSSEY_GENERAL_RESULT_ROI = (100, 506, 1107, 173)
ODYSSEY_ATTR_ROI = (1000, 300, 280, 360)
ODYSSEY_EXIT_SELECTION_BOX = [463, 198, 509, 200]
ODYSSEY_ATTRIBUTE_BOX = [268, 533, 780, 121]
# 当前版本战斗中的「武将技能」浮层：源码中心点会落在手牌上，右侧空白可关闭。
ODYSSEY_BLANK_DISMISS_BOX = [1180, 480, 40, 40]
ODYSSEY_ATTR_TEMPLATE = "odyssey_attr_button.png"
# 地图特殊节点：参照旧版「继续挑战.json」中的节点模板和事件顺序。
ODYSSEY_MAP_SPECIAL_NODES = (
    ("baqing", "odyssey_node_baqing.png", 0.70, "巴清商店", 1),
    ("lubuwei", "odyssey_node_lubuwei.png", 0.70, "吕不韦商店", 2),
    ("shichangshi", "odyssey_node_shichangshi.png", 0.70, "十常侍", 3),
    ("fufu", "odyssey_node_fufu.png", 0.70, "朏朏", 4),
    ("gouka", "odyssey_node_gouka.png", 0.70, "狗卡", 5),
    ("zhugeliang", "odyssey_node_zhugeliang.png", 0.70, "诸葛亮", 6),
    ("fudai", "odyssey_node_fudai.png", 0.70, "福袋", 8),
    ("zuoci", "odyssey_node_zuoci.png", 0.70, "左慈", 9),
)
ODYSSEY_FUFU_OPTIONS = ("我来帮你", "讨价还价", "快睡午觉")
ODYSSEY_ZUOCI_OPTIONS = ("随机一项战役", "两项", "加成最高", "加成最低", "翻倍", "交换")
ODYSSEY_GOUKA_OPTIONS = ("拒绝投喂", "停止转动")
ODYSSEY_HUODUI_OPTIONS = ("固本培元", "厉兵秣马", "劫营速战", "以逸待劳", "稳中求进")
ODYSSEY_SHICHANGSHI_CURSES = (
    "你无法打出桃",
    "你获得的战法牌",
    "你无法获得太平百钱",
    "你无法打出装备牌",
)
ODYSSEY_EVENT_OPTIONS = (
    "不关我事",
    "无视",
    "杀帅",
    "假意应允",
    "回绝",
    "密道撤离",
    "好心规劝",
    "大声恐吓",
    "在暗处",
    "让她离开",
    "搜查船只",
    "披甲上阵",
    "试图叫醒",
    "另谋他策",
    "另寻他人",
    "官府告发",
    "袖手旁观",
    "拒绝迷信",
    "同意",
    "武",
    "分粮诱敌",
    "条件",
    "一个",
    "要这",
    "我？",
    "海外",
    "放歌",
    "看看",
    "赶路",
)
ODYSSEY_BATTLE_EVENT_OPTIONS = ("还是走吧", "连夜抓紧", "给钱吧", "不予搭理", "径直离去", "人间之事")
ODYSSEY_SHOP_BAG_TEMPLATE = "odyssey_shop_bag.png"
ODYSSEY_SHOP_TOKEN_TEMPLATE = "odyssey_shop_lubu_token.png"
ODYSSEY_SHOP_CONFIRM_TEMPLATE = "odyssey_shop_confirm.png"
ODYSSEY_SHOP_BAG_ROI = (608, 155, 603, 217)
ODYSSEY_SHOP_TOKEN_ROI = (591, 122, 631, 295)
ODYSSEY_SHOP_CONFIRM_ROI = (410, 458, 203, 75)
ODYSSEY_SHOP_BAG_OFFSET = (-16, 122, 5, -65)
ODYSSEY_SHOP_TOKEN_OFFSET = (-19, 136, 24, -90)
REWARD_PANEL_ROI = (522, 171, 171, 377)
GIFT_TITLE_ROI = (580, 104, 201, 55)
EVENT_OPTIONS_ROI = (62, 541, 1099, 49)
ODYSSEY_HUODUI_ROI = (85, 533, 519, 44)
# 源码 my_task「千里走单骑」根节点的主页导航。
ODYSSEY_GAME_BATTLE_ROI = (880, 249, 247, 232)
ODYSSEY_GAME_ODYSSEY_ROI = (355, 289, 254, 192)
ODYSSEY_GAME_LOGIN_ROI = (549, 487, 190, 63)
ODYSSEY_EVENT_BATTLE_FIGHT_ROI = (466, 534, 370, 75)
BATTLE_MENU_POINT = (1225, 77)
# 战斗菜单里的「任务」入口与任务面板右上角返回箭头（1280x720）。
DAILY_TASK_ICON = [1039, 46, 81, 85]
DAILY_BACK_BUTTON = [1202, 78, 52, 27]
DAILY_TASK_DESC_TO_TAIL = {
    "打出8张闪": "夷",
    "打出4张桃": "春",
    "打出4张怒": "冠",
    "打出2张易": "变",
    "打出8张装备牌": "装",
    "打出4张识破": "劳",
    "打出4张破坏卸甲": "薪",
    "打出4张阵前对决": "斗",
    "打出4张烈火焚城": "原",
    "打出4张夺粮劫营": "夺",
    "打出2张烽火狼烟": "天",
    "打出4张多多益善": "穷",
    "打出2张箭雨齐射": "下",
    "打出2张先拔头筹": "头",
    "打出16张杀": "腾",
    "进行8局游戏": "风",
    "获得4局胜利": "平",
    "弃置16张牌": "车",
    "造成16伤害": "靡",
    "打出8张战法牌": "谋",
}
DAILY_TASK_TAILS = tuple(DAILY_TASK_DESC_TO_TAIL.values())


def _normalize_daily_desc(text: str) -> str:
    return re.sub(r"\d+", "", str(text)).replace("张", "").strip()


def _daily_tails_from_entries(entries: list[str]) -> set[str]:
    tails: set[str] = set()
    for raw in entries:
        text = str(raw).strip()
        if not text:
            continue
        if len(text) == 1 and text in DAILY_TASK_TAILS:
            tails.add(text)
            continue
        hit = DAILY_TASK_DESC_TO_TAIL.get(text)
        if hit is None:
            normalized = _normalize_daily_desc(text)
            if len(normalized) >= 3:
                for desc, tail in DAILY_TASK_DESC_TO_TAIL.items():
                    if _normalize_daily_desc(desc) == normalized:
                        hit = tail
                        break
        if hit is None and len(text) >= 3:
            for desc, tail in DAILY_TASK_DESC_TO_TAIL.items():
                if text in desc or desc in text:
                    hit = tail
                    break
        if hit:
            tails.add(hit)
    return tails

EVENT_SAFE_KEYWORDS = (
    "不关我事",
    "无视",
    "杀帅",
    "假意应允",
    "回绝",
    "密道撤离",
    "好心规劝",
    "大声恐吓",
    "在暗处",
    "让她离开",
    "搜查船只",
    "披甲上阵",
    "试图叫醒",
    "另谋他策",
    "另寻他人",
    "官府告发",
    "袖手旁观",
    "拒绝迷信",
    "同意",
    "武",
    "分粮诱敌",
    "条件",
    "一个",
    "要这",
    "我？",
    "海外",
    "放歌",
    "看看",
    "赶路",
)

PRIMARY_REWARD = {"cat1": "信物", "cat2": "驰援", "cat3": "资助"}
BAN_REWARD = {"cat4": "信物", "cat5": "驰援", "cat6": "资助"}


def _split_names(text: Any) -> list[str]:
    parts = re.split(r"[,，、;；\s]+", str(text or ""))
    return [part.strip() for part in parts if part.strip()]


def _core(name: str) -> str:
    value = str(name or "").strip()
    value = value.replace("赠礼", "")
    return value.strip()


def _normalize(text: str) -> str:
    return "".join(
        ch
        for ch in str(text or "")
        if "\u4e00" <= ch <= "\u9fff" or (ch.isascii() and ch.isalnum())
    )


def _center(box: list[int]) -> tuple[int, int]:
    x, y, w, h = box[:4]
    return int(x + w / 2), int(y + h / 2)


def _shifted(box: list[int], dx: int, dy: int) -> list[int]:
    return [box[0] + dx, box[1] + dy, box[2], box[3]]


def _offset_box(box: list[int], offset: tuple[int, int, int, int]) -> list[int]:
    dx, dy, dw, dh = offset
    return [box[0] + dx, box[1] + dy, max(1, box[2] + dw), max(1, box[3] + dh)]


class OdysseyStepEngine:
    def __init__(self, session: "Session"):
        self.session = session
        self.values = dict(session.run_data.get("task_values") or {})
        self._engine_kind = "odyssey"
        self.done = False
        self.finished_reason = ""
        self.started = False
        self.seen_challenge = False
        self.last_screen = ""
        self.pick_general = str(self.values.get("pick_general") or "吕布").strip()
        self.fight_shichangshi = bool(self.values.get("fight_shichangshi", True))
        self.new_challenge_phase = ""
        self.new_challenge_preparing = False
        self.new_challenge_action_at = 0.0
        self.general_selected = False
        self.in_event = False
        self.map_floor: int | None = None
        self.map_tried: set[tuple[int, int]] = set()
        self.map_clicked_at = 0.0
        self.map_entered_at = 0.0
        self.map_selected: dict[str, Any] | None = None
        self.shop_active = False
        self.shop_bought = False
        self.shop_bought_token = False
        self.shop_pending = ""
        self.shop_exit_pending = False
        self.auto_buy = bool(self.values.get("auto_buy", True))
        self.gift_pending: dict[str, Any] | None = None
        self.gift_claimed: dict[str, set[str]] = {"cat1": set(), "cat2": set(), "cat3": set()}
        self.gift_lists = {cat: self._names(self.values.get(f"{cat}_list")) for cat in ("cat1", "cat2", "cat3")}
        self.ban_lists = {cat: self._names(self.values.get(f"{cat}_list")) for cat in ("cat4", "cat5", "cat6")}
        self.priority = [str(item).strip() for item in _split_names(self.values.get("fallback_priority")) if str(item).strip()]
        if not self.priority:
            self.priority = ["资助", "驰援", "并肩作战", "武将牌"]
        self.collect_pairs = bool(self.values.get("collect_pairs", True))
        self.auto_loop = bool(self.values.get("auto_loop", True))
        self.max_levels = int(self.values.get("max_levels") or 200)
        self.known_logs: set[str] = set()
        self.unknown_logged: set[str] = set()
        self.unknown_key = ""
        self.unknown_since = 0.0
        self.unknown_blank_clicks = 0
        self._continue_clicked_at = 0.0
        self.daily_enabled = bool(self.values.get("daily_refresh", False))
        self.daily_skips = [
            str(item).strip() for item in (self.values.get("refresh_skips") or []) if str(item).strip()
        ]
        self.daily_tails = _daily_tails_from_entries(self.daily_skips)
        self.daily_done = False
        self.daily_stage = ""
        self.daily_stage_at = 0.0
        self.daily_refresh_count = 0

    # ------------------------------------------------------------------ 辅助

    @staticmethod
    def _names(raw: Any) -> list[str]:
        names: list[str] = []
        for raw_name in _split_names(raw):
            name = _core(raw_name)
            if name and name not in names:
                names.append(name)
        return names

    def _log(self, level: str, text: str) -> None:
        self.session.log(level, f"[Odyssey] {text}")

    def _once(self, key: str, level: str, text: str) -> None:
        if key not in self.known_logs:
            self.known_logs.add(key)
            self._log(level, text)

    def _click(self, context: Any, box: list[int], *, wait: float = 0.35) -> None:
        x, y = _center(box)
        try:
            job = context.tasker.controller.post_click(x, y)
            deadline = time.time() + 4
            while time.time() < deadline:
                if job.done:
                    break
                time.sleep(0.02)
        except Exception as exc:  # noqa: BLE001
            self._log("WARN", f"点击 ({x},{y}) 失败：{exc}")
        time.sleep(wait)
        # 任何已识别动作发生后就重置未知画面计时；未知画面自身的空白点击在调用后恢复。
        self.unknown_key = ""
        self.unknown_blank_clicks = 0

    def _find_exact(self, items: list[TextItem], label: str) -> TextItem | None:
        for item in items:
            if item.text.strip() == label:
                return item
        return None

    def _find_contains(self, items: list[TextItem], label: str) -> TextItem | None:
        for item in items:
            if label in item.text:
                return item
        return None

    def _has(self, items: list[TextItem], label: str) -> bool:
        return any(label in item.text for item in items)

    @staticmethod
    def _item_in_roi(item: TextItem, roi: tuple[int, int, int, int]) -> bool:
        cx = item.box[0] + item.box[2] / 2
        cy = item.box[1] + item.box[3] / 2
        return roi[0] <= cx <= roi[0] + roi[2] and roi[1] <= cy <= roi[1] + roi[3]

    def _post_input_text(self, context: Any, text: str) -> None:
        try:
            job = context.tasker.controller.post_input_text(text)
            deadline = time.time() + 4
            while time.time() < deadline:
                if getattr(job, "done", True):
                    break
                time.sleep(0.02)
        except Exception as exc:  # noqa: BLE001
            self._log("WARN", f"输入文字失败：{exc}")
        time.sleep(0.6)

    def _search_box_box(self, items: list[TextItem]) -> list[int]:
        for item in items:
            if self._item_in_roi(item, ODYSSEY_SEARCH_BOX_ROI) and (
                "请输入文字" in item.text or "文字" in item.text
            ):
                return item.box
        return list(ODYSSEY_SEARCH_BOX_ROI)

    def _search_button_box(self, items: list[TextItem]) -> list[int]:
        for item in items:
            if not self._item_in_roi(item, ODYSSEY_SEARCH_BUTTON_ROI):
                continue
            if "搜索" in item.text or item.text.strip() in ("搜", "索"):
                return item.box
        return list(ODYSSEY_SEARCH_BUTTON_ROI)

    def _general_result_item(self, items: list[TextItem]) -> TextItem | None:
        for item in items:
            if not self._item_in_roi(item, ODYSSEY_GENERAL_RESULT_ROI):
                continue
            text = item.text.strip()
            if text and (self.pick_general in text or text in self.pick_general):
                return item
        return None

    def _start_button_item(self, items: list[TextItem]) -> TextItem | None:
        for item in items:
            if "开始挑战" in item.text and self._item_in_roi(item, ODYSSEY_START_BUTTON_ROI):
                return item
        return None

    def _general_attr_visible(self, context: Any, image: Any, items: list[TextItem]) -> bool:
        for item in items:
            if "战役属性" not in item.text:
                continue
            cx = item.box[0] + item.box[2] / 2
            cy = item.box[1] + item.box[3] / 2
            if cx > 1000 and 250 <= cy <= 660:
                return True
        try:
            if template_boxes(
                context,
                image,
                ODYSSEY_ATTR_TEMPLATE,
                roi=ODYSSEY_ATTR_ROI,
                threshold=0.7,
            ):
                return True
        except Exception:  # noqa: BLE001
            pass
        try:
            labels = ocr_items(context, image, roi=ODYSSEY_ATTR_ROI)
        except Exception:  # noqa: BLE001
            return False
        return any("战役属性" in item.text for item in labels)

    def _handle_general_select(self, context: Any, image: Any, items: list[TextItem]) -> None:
        self.new_challenge_preparing = True
        if self.new_challenge_phase == "opening_selector":
            self.new_challenge_phase = ""
        if self._general_attr_visible(context, image, items):
            self._log("INFO", "新开局：已选中武将，关闭选将面板")
            self._click(context, ODYSSEY_EXIT_SELECTION_BOX, wait=0.85)
            self.general_selected = True
            self.new_challenge_phase = "ready_start"
            self.new_challenge_action_at = time.time()
            return
        phase = self.new_challenge_phase
        if phase in ("", "ready_start"):
            self._log("INFO", f"新开局：打开武将搜索，目标 {self.pick_general}")
            self._click(context, self._search_box_box(items), wait=0.6)
            self.new_challenge_phase = "input"
            self.new_challenge_action_at = time.time()
            return
        if phase == "input":
            self._log("INFO", f"新开局：输入武将名 {self.pick_general}")
            self._post_input_text(context, self.pick_general)
            self.new_challenge_phase = "search"
            return
        if phase == "search":
            self._log("INFO", "新开局：点击搜索")
            self._click(context, self._search_button_box(items), wait=0.65)
            self.new_challenge_phase = "results"
            self.new_challenge_action_at = time.time()
            return
        if phase == "results":
            item = self._general_result_item(items)
            if item is not None:
                shifted = [item.box[0], item.box[1] - 40, item.box[2], item.box[3] + 19]
                self._log("INFO", f"新开局：选择武将 {item.text.strip()}")
                self._click(context, shifted, wait=0.65)
                self.new_challenge_phase = "selected"
                self.new_challenge_action_at = time.time()
            elif time.time() - self.new_challenge_action_at > 8.0:
                self._log("WARN", f"新开局：未找到武将 {self.pick_general}，重新搜索")
                self.new_challenge_phase = ""
                self.new_challenge_action_at = time.time()
            else:
                time.sleep(0.4)
            return
        if phase == "selected":
            if time.time() - self.new_challenge_action_at > 6.0:
                self._log("WARN", "新开局：选择武将后未出现战役属性，重试")
                self.new_challenge_phase = "results"
                self.new_challenge_action_at = time.time()
            else:
                time.sleep(0.4)
            return
        self.new_challenge_phase = ""
        time.sleep(0.3)

    def _floor(self, items: list[TextItem]) -> int | None:
        text = " ".join(item.text for item in items)
        match = re.search(r"当前挑战[^\d]{0,8}(\d+)", text)
        if match:
            return int(match.group(1))
        return None

    def _finish(self, reason: str) -> None:
        if not self.done:
            self.finished_reason = reason
            self.done = True
            self._log("OK", f"结束：{reason}")

    def _reset_for_next_run(self) -> None:
        # 源码在「领取奖励 / 点击空白」之后回到「千里开局」，自动开启下一局。
        self.started = False
        self.seen_challenge = False
        self.general_selected = False
        self.new_challenge_phase = ""
        self.new_challenge_preparing = False
        self.new_challenge_action_at = 0.0
        self._continue_clicked_at = 0.0
        self.in_event = False
        self.map_floor = None
        self.map_tried.clear()
        self.map_selected = None
        self.map_clicked_at = 0.0
        self.map_entered_at = 0.0
        self.shop_active = False
        self.shop_bought = False
        self.shop_bought_token = False
        self.shop_pending = ""
        self.shop_exit_pending = False
        self.gift_pending = None
        self.gift_claimed = {"cat1": set(), "cat2": set(), "cat3": set()}
        self.daily_done = False
        self.daily_stage = ""
        self.daily_stage_at = 0.0
        self.daily_refresh_count = 0
        self.unknown_key = ""
        self.unknown_since = 0.0
        self.unknown_blank_clicks = 0

    # ------------------------------------------------------------------ 赠礼

    def _gift_pair_file(self) -> Path:
        return self.session.root / "gift_pairs.json"

    def _pairs(self) -> dict[str, str]:
        path = self._gift_pair_file()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            pairs = raw.get("pairs") if isinstance(raw, dict) else raw
            if not isinstance(pairs, dict):
                return {}
            return {_core(key): _core(value) for key, value in pairs.items() if _core(key) and _core(value)}
        except (OSError, ValueError, json.JSONDecodeError):
            return {}

    def _record_pair(self, name: str, title: str) -> None:
        if not self.collect_pairs:
            return
        name_core, title_core = _core(name), _core(title)
        if not name_core or not title_core:
            return
        pairs = self._pairs()
        if pairs.get(name_core) == title_core:
            return
        pairs[name_core] = title_core
        payload = {
            "version": 1,
            "updated_at": datetime.now().isoformat(timespec="seconds"),
            "pairs": pairs,
        }
        path = self._gift_pair_file()
        try:
            temp = path.with_suffix(".tmp")
            temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            temp.replace(path)
        except OSError:
            pass
        self._log("INFO", f"记录赠礼名/字对照：{name_core} -> {title_core}")

    def _gift_name_in_list(self, name: str, category: str) -> bool:
        core = _core(name)
        return any(core == item or item in core for item in self.gift_lists[category])

    def _category_for(self, label: str) -> str | None:
        core = _core(label)
        for category in ("cat1", "cat2", "cat3"):
            for name in self.gift_lists[category]:
                if name in core and name not in self.gift_claimed[category]:
                    return category
        return None

    def _banned_for(self, name: str, category: str) -> set[str]:
        if category != "fallback":
            return set()
        core = _core(name)
        banned: set[str] = set()
        for cat, reward in BAN_REWARD.items():
            if any(item in core for item in self.ban_lists[cat]):
                banned.add(reward)
        return banned

    def _reward_plan(self, category: str) -> list[str]:
        if category == "cat1":
            plan = ["信物"] + self.priority
        elif category == "cat2":
            plan = ["驰援"] + [item for item in self.priority if item != "驰援"] + ["信物"]
        elif category == "cat3":
            plan = ["资助"] + [item for item in self.priority if item != "资助"] + ["信物"]
        else:
            plan = list(self.priority) + ["信物"]
        result: list[str] = []
        for item in plan:
            if item and item not in result:
                result.append(item)
        return result

    def _choose_general(self, context: Any, image: Any) -> bool:
        options = ocr_items(context, image, GENERAL_LIST_ROI)
        if not options:
            return False
        labels = [item for item in options if "赠礼" in item.text or item.text.strip()]
        chosen: tuple[str, TextItem] | None = None
        for category in ("cat1", "cat2", "cat3"):
            for name in self.gift_lists[category]:
                if name in self.gift_claimed[category]:
                    continue
                for item in labels:
                    if name in _core(item.text):
                        chosen = (category, item)
                        break
                if chosen:
                    break
            if chosen:
                break

        category = "fallback"
        if chosen is None:
            # 跟踪名单都没对上时，选一个没被显式屏蔽的赠礼，保证模态面板不会卡住。
            candidates = [item for item in labels if "赠礼" in item.text]
            if not candidates:
                return False
            for item in candidates:
                if not self._banned_for(item.text, "fallback"):
                    chosen = ("fallback", item)
                    break
            if chosen is None:
                chosen = ("fallback", candidates[0])
            category = "fallback"
        else:
            category = chosen[0]

        _category, item = chosen
        self.gift_pending = {
            "name": _core(item.text),
            "label": item.text,
            "category": category,
            "entered": False,
        }
        self._log("INFO", f"赠礼选择：{item.text}（{category}）")
        # 详情页会分步渲染三层奖励；等它完全展开再读，避免只看到第一层就误点。
        self._click(context, item.box, wait=2.1)
        return True

    def _gift_title(self, context: Any, image: Any) -> str:
        items = ocr_items(context, image, GIFT_TITLE_ROI)
        for item in items:
            if "赠礼" in item.text:
                return item.text
        for item in items:
            if item.text.strip():
                return item.text
        return ""

    def _infer_gift_category(self, title: str) -> str:
        reverse = {value: key for key, value in self._pairs().items()}
        name = reverse.get(_core(title), _core(title))
        for category in ("cat1", "cat2", "cat3"):
            for listed in self.gift_lists[category]:
                if listed in name or name in listed:
                    return category
        return "fallback"

    def _handle_gift_selection(self, context: Any, image: Any) -> bool:
        self.in_event = False
        return self._choose_general(context, image)

    def _handle_gift_detail(self, context: Any, image: Any) -> bool:
        self.in_event = False
        title = self._gift_title(context, image)
        pending = self.gift_pending
        if pending is None:
            name = _core(title)
            category = self._infer_gift_category(title)
            pending = {"name": name, "label": title, "category": category, "entered": False}
            self.gift_pending = pending
            self._log("INFO", f"从详情页识别赠礼：{title}（{category}）")
        if not pending.get("entered"):
            pending["entered"] = True
            if pending["category"] == "cat1":
                self.gift_claimed["cat1"].add(pending["name"])
            self._record_pair(pending["name"], title or pending["label"])

        rewards = ocr_items(context, image, REWARD_PANEL_ROI)
        if not rewards:
            return False
        plan = self._reward_plan(pending["category"])
        banned = self._banned_for(pending["name"], pending["category"])
        filtered = [item for item in plan if item not in banned]
        if not filtered:
            filtered = plan
        chosen: TextItem | None = None
        chosen_reward = ""
        for reward in filtered:
            normalized_reward = _normalize(reward)
            best: tuple[int, int, TextItem] | None = None
            for item in rewards:
                normalized_text = _normalize(item.text)
                if not normalized_text:
                    continue
                if normalized_text == normalized_reward or normalized_text.startswith(normalized_reward):
                    score = 0
                elif normalized_reward in normalized_text:
                    score = 1
                else:
                    continue
                if score == 0:
                    candidate = (score, len(normalized_text), item)
                else:
                    candidate = (score, len(normalized_text), item)
                if best is None or candidate[:2] < best[:2]:
                    best = candidate
            if best is not None:
                chosen = best[2]
                chosen_reward = reward
                break
        if chosen is None:
            key = f"reward_missing:{pending['name']}:{':' .join(plan)}"
            self._once(key, "WARN", f"赠礼详情页没有找到可点奖励（计划 {filtered}）")
            return False

        if chosen_reward in PRIMARY_REWARD.values() and pending["category"] in ("cat2", "cat3"):
            primary = PRIMARY_REWARD[pending["category"]]
            if chosen_reward == primary:
                self.gift_claimed[pending["category"]].add(pending["name"])
                self._log("INFO", f"{pending['category']} 已领取 {pending['name']}（{primary}）")
        self._log("INFO", f"选择奖励：{pending['name']} -> {chosen_reward}（{pending['category']}）")
        if filtered and chosen_reward != filtered[0]:
            self._log(
                "INFO",
                f"首选奖励「{filtered[0]}」不在面板上，当前识别："
                + " / ".join(item.text.strip() for item in rewards[:8]),
            )
        pending["clicked"] = chosen_reward
        self._click(context, chosen.box, wait=0.85)
        return True

    # ------------------------------------------------------------------ 事件/战斗

    def _event_option(self, context: Any, image: Any) -> bool:
        items = ocr_items(context, image, EVENT_OPTIONS_ROI)
        if not items:
            return False
        for keyword in EVENT_SAFE_KEYWORDS:
            for item in items:
                if keyword in _normalize(item.text):
                    self._log("INFO", f"选择事件选项：{item.text.strip()[:40]}")
                    self._click(context, item.box, wait=0.75)
                    return True
        return False

    def _special_event(self, context: Any, image: Any, items: list[TextItem]) -> bool:
        # 按源码「继续战斗」的 next 顺序：十常侍、朏朏、狗卡、诸葛亮、火堆、福袋、左慈。
        for label in ("选择事件", "选择武将", "请点击继续"):
            item = self._find_exact(items, label) or self._find_contains(items, label)
            if item is not None:
                self._log("INFO", f"特殊事件：点击「{label}」")
                self._click(context, item.box, wait=0.65)
                return True
        # 十常侍事件先于左慈选项判断：其蛊惑描述里也可能出现“翻倍”等左慈选项词。
        if (
            self._has(items, "十二阉人")
            or self._has(items, "十常侍的蛊惑")
            or self._has(items, "请选择一项蛊惑")
        ):
            if self.fight_shichangshi:
                self._log("INFO", "十常侍：点击战斗拿取账簿")
                self._click(context, [241, 296, 130, 99], wait=0.75)
                return True
            for option in ODYSSEY_SHICHANGSHI_CURSES:
                item = self._find_contains(items, option)
                if item is not None:
                    self._log("INFO", f"十常侍事件：{item.text.strip()[:40]}")
                    self._click(context, item.box, wait=0.75)
                    return True
        for option in ODYSSEY_FUFU_OPTIONS:
            item = self._find_contains(items, option)
            if item is not None:
                self._log("INFO", f"朏朏事件：{item.text.strip()[:40]}")
                self._click(context, item.box, wait=0.75)
                return True
        for option in ODYSSEY_GOUKA_OPTIONS:
            item = self._find_contains(items, option)
            if item is not None:
                self._log("INFO", f"狗卡事件：{item.text.strip()[:40]}")
                self._click(context, item.box, wait=0.75)
                return True
        if self._has(items, "占星术士"):
            self._log("INFO", "诸葛亮事件：点击占星术士")
            self._click(context, [886, 295, 81, 116], wait=0.75)
            return True
        if self.in_event:
            try:
                fire_choices = ocr_items(context, image, ODYSSEY_HUODUI_ROI)
            except Exception:  # noqa: BLE001
                fire_choices = []
            for option in ODYSSEY_HUODUI_OPTIONS:
                for item in fire_choices:
                    if option in item.text:
                        self._log("INFO", f"火堆选项：{item.text.strip()[:40]}")
                        self._click(context, item.box, wait=0.75)
                        return True
            try:
                event_choices = ocr_items(context, image, EVENT_OPTIONS_ROI)
            except Exception:  # noqa: BLE001
                event_choices = []
            for option in ODYSSEY_EVENT_OPTIONS:
                for item in event_choices:
                    if option in item.text:
                        self._log("INFO", f"事件选项：{item.text.strip()[:40]}")
                        self._click(context, item.box, wait=0.75)
                        return True
            stay = self._find_contains(items, "坚持留下")
            if stay is not None:
                self._log("INFO", "项羽事件：坚持留下")
                self._click(context, stay.box, wait=0.75)
                return True
            try:
                battle_choices = ocr_items(context, image, (61, 541, 1115, 71))
            except Exception:  # noqa: BLE001
                battle_choices = []
            for option in ODYSSEY_BATTLE_EVENT_OPTIONS:
                for item in battle_choices:
                    if option in item.text:
                        self._log("INFO", f"战斗事件选项：{item.text.strip()[:40]}")
                        self._click(context, item.box, wait=0.75)
                        return True
            for label in ("确认", "确定"):
                item = self._find_exact(items, label)
                if item is not None:
                    self._log("INFO", f"事件结果：点击「{label}」")
                    self._click(context, item.box, wait=0.75)
                    return True
            try:
                fight_choices = ocr_items(
                    context, image, ODYSSEY_EVENT_BATTLE_FIGHT_ROI
                )
            except Exception:  # noqa: BLE001
                fight_choices = []
            for item in fight_choices:
                if "与" in item.text:
                    self._log("INFO", f"事件战斗：{item.text.strip()[:40]}")
                    self._click(context, item.box, wait=0.75)
                    return True
        for option in ODYSSEY_ZUOCI_OPTIONS:
            item = self._find_contains(items, option)
            if item is not None:
                self._log("INFO", f"左慈事件：{item.text.strip()[:40]}")
                self._click(context, item.box, wait=0.75)
                return True
        # 从事件中断后恢复时 in_event 可能为 false；源码「继续战斗」也会直接处理「事件战斗」。
        if not self.in_event:
            try:
                fight_choices = ocr_items(
                    context, image, ODYSSEY_EVENT_BATTLE_FIGHT_ROI
                )
            except Exception:  # noqa: BLE001
                fight_choices = []
            for item in fight_choices:
                if "与" in item.text:
                    self._log("INFO", f"事件战斗：{item.text.strip()[:40]}")
                    self._click(context, item.box, wait=0.75)
                    return True
        return False

    def _game_main_navigation(
        self, context: Any, image: Any, items: list[TextItem] | None = None
    ) -> bool:
        # 对应源码 my_task 根路径：千里单骑 → 点击登录 / 启动游戏 / 点击战役，
        # 点击战役后走「点击千里」。启动游戏仍由独立的「启动游戏」任务负责。
        try:
            entries = ocr_items(context, image, ODYSSEY_GAME_ODYSSEY_ROI)
        except Exception:  # noqa: BLE001
            entries = []
        for label in ("千里单骑", "千里", "单骑"):
            for item in entries:
                if label in item.text:
                    self._log("INFO", f"主页面：点击{label}入口")
                    self._click(context, item.box, wait=3.3)
                    return True
        # 当前战役卡片布局与源码 ROI 不完全相同，允许从整屏 OCR 里找入口。
        if items:
            for label in ("千里单骑", "千里", "单骑"):
                for item in items:
                    if label in item.text:
                        self._log("INFO", f"主页面：点击{label}入口")
                        self._click(context, item.box, wait=3.3)
                        return True
        try:
            logins = ocr_items(context, image, ODYSSEY_GAME_LOGIN_ROI)
        except Exception:  # noqa: BLE001
            logins = []
        for item in logins:
            if "点击登录" in item.text:
                self._log("INFO", "主页面：点击登录")
                self._click(context, item.box, wait=5.5)
                return True
        try:
            battles = ocr_items(context, image, ODYSSEY_GAME_BATTLE_ROI)
        except Exception:  # noqa: BLE001
            battles = []
        for item in battles:
            if "战役" in item.text:
                self._log("INFO", "主页面：点击战役")
                self._click(context, item.box, wait=3.3)
                return True
        return False

    def _handle_map(self, context: Any, image: Any, items: list[TextItem]) -> bool:
        # 地图刚出现时节点有时还在淡入，太早点会落空；点完一次也先留出转场时间。
        if time.time() - self.map_entered_at < 0.75 or time.time() - self.map_clicked_at < 1.6:
            time.sleep(0.25)
            return True
        floor = self._floor(items)
        if floor is not None and floor >= self.max_levels:
            if not self.auto_loop:
                self._finish(f"已达到设定层数 {self.max_levels}")
                return True
        if floor is not None and floor != self.map_floor:
            self.map_floor = floor
            self.map_tried.clear()
            self.map_selected = None
        self.in_event = False

        # 地图上的节点第一次点击只是选中；再点一次同一个节点才会进入。
        if self.map_selected is not None:
            selected = self.map_selected
            self.map_selected = None
            self.map_tried.add(selected["key"])
            self.in_event = selected["kind"] != "battle"
            center = _center(selected["box"])
            self._log("INFO", f"地图 {floor if floor is not None else '?'} 层，再次点击已选节点（{center[0]},{center[1]}）")
            self.map_clicked_at = time.time()
            self._click(context, selected["box"], wait=1.05)
            return True

        candidates: list[tuple[int, list[int], float, str]] = []
        for kind, template, threshold, _label, priority in ODYSSEY_MAP_SPECIAL_NODES:
            for box, score in template_boxes(context, image, template, threshold=threshold):
                if self._in_map_area(box):
                    candidates.append((priority, box, score, kind))
        for box, score in template_boxes(context, image, "odyssey_battle.png", threshold=0.82):
            if self._in_map_area(box):
                candidates.append((0, _shifted(box, 0, -32), score, "battle"))
        for box, score in template_boxes(context, image, "odyssey_rest.png", threshold=0.84):
            if self._in_map_area(box):
                candidates.append((7, box, score, "rest"))
        if not candidates:
            self._once(
                "map_unknown",
                "WARN",
                "地图上没有匹配到已支持的节点（当前支持战斗、商店、狗卡、朏朏、左慈、十常侍、诸葛亮、福袋、火堆）",
            )
            return False
        candidates.sort(key=lambda item: (item[0], -item[2]))
        allowed = []
        for candidate in candidates:
            center = _center(candidate[1])
            key = (center[0] // 20, center[1] // 20)
            if key not in self.map_tried:
                allowed.append((candidate, key))
        if not allowed:
            self.map_tried.clear()
            allowed = []
            for candidate in candidates:
                center = _center(candidate[1])
                allowed.append((candidate, (center[0] // 20, center[1] // 20)))
        (priority, box, score, kind), key = allowed[0]
        self.map_selected = {"box": box, "key": key, "kind": kind}
        self.in_event = kind != "battle"
        center = _center(box)
        kind_label = {
            "battle": "战斗",
            "rest": "火堆",
            "gouka": "狗卡",
            "fufu": "朏朏",
            "zuoci": "左慈",
            "shichangshi": "十常侍",
            "zhugeliang": "诸葛亮",
            "fudai": "福袋",
            "lubuwei": "吕不韦商店",
            "baqing": "巴清商店",
        }.get(kind, kind)
        self._log(
            "INFO",
            f"地图 {floor if floor is not None else '?'} 层，选择{kind_label}节点（{center[0]},{center[1]} 分数 {score:.2f}）",
        )
        self.map_clicked_at = time.time()
        self._click(context, box, wait=1.05)
        return True

    @staticmethod
    def _in_map_area(box: list[int]) -> bool:
        x, y, w, h = box[:4]
        return 300 <= x <= 1250 and 200 <= y <= 690 and w > 0 and h > 0

    @staticmethod
    def _find_purchase_button(items: list[TextItem]) -> TextItem | None:
        candidates = [item for item in items if "购买" in item.text and item.text.strip() != "购买"]
        if not candidates:
            candidates = [item for item in items if "购买" in item.text]
        if not candidates:
            return None
        # 弹窗标题在上方，真正的购买按钮在下方（可能带价格，如「20购买」）。
        return max(candidates, key=lambda item: item.box[1] + item.box[3])

    def _shop_confirm_button(self, context: Any, image: Any, items: list[TextItem]) -> list[int] | None:
        try:
            boxes = template_boxes(
                context,
                image,
                ODYSSEY_SHOP_CONFIRM_TEMPLATE,
                roi=ODYSSEY_SHOP_CONFIRM_ROI,
                threshold=0.5,
            )
            if boxes:
                return boxes[0][0]
        except Exception:  # noqa: BLE001
            pass
        button = self._find_purchase_button(items)
        return button.box if button is not None else None

    def _handle_purchase(self, context: Any, image: Any, items: list[TextItem]) -> bool:
        cancel = self._find_exact(items, "取消")
        pending = self.shop_pending
        if not pending:
            if (
                self.auto_buy
                and not self.shop_bought
                and self._find_contains(items, "行囊") is not None
            ):
                pending = "bag"
            if (
                not pending
                and not self.shop_bought_token
                and self._find_contains(items, "吕布信物") is not None
            ):
                pending = "token"
        if pending == "bag" and not self.auto_buy:
            if cancel is not None:
                self._log("INFO", "已关闭自动购买行囊，取消本次购买")
                self.shop_pending = ""
                self._click(context, cancel.box, wait=0.65)
                return True
        if pending:
            button = self._shop_confirm_button(context, image, items)
            if button is not None:
                if pending == "bag":
                    self.shop_bought = True
                    self._log("INFO", "购买行囊")
                else:
                    self.shop_bought_token = True
                    self._log("INFO", "购买吕布信物")
                self.shop_pending = ""
                self._click(context, button, wait=0.85)
                return True
        if cancel is not None:
            self._log("INFO", "取消本次商品购买")
            self.shop_pending = ""
            self._click(context, cancel.box, wait=0.65)
            return True
        return False

    def _shop_item_card(
        self,
        context: Any,
        image: Any,
        template: str,
        roi: tuple[int, int, int, int],
        offset: tuple[int, int, int, int],
    ) -> list[int] | None:
        try:
            boxes = template_boxes(context, image, template, roi=roi, threshold=0.8)
        except Exception:  # noqa: BLE001
            boxes = []
        if boxes:
            return _offset_box(boxes[0][0], offset)
        return None

    def _handle_shop(self, context: Any, image: Any, items: list[TextItem]) -> bool:
        if self.auto_buy and not self.shop_bought:
            bag_box = self._shop_item_card(
                context, image, ODYSSEY_SHOP_BAG_TEMPLATE, ODYSSEY_SHOP_BAG_ROI, ODYSSEY_SHOP_BAG_OFFSET
            )
            if bag_box is not None:
                self.shop_pending = "bag"
                self._log("INFO", "查看商店行囊")
                self._click(context, bag_box, wait=0.75)
                return True
            bag = self._find_exact(items, "行囊") or self._find_contains(items, "行囊")
            if bag is not None:
                self.shop_pending = "bag"
                self._log("INFO", "查看商店行囊")
                self._click(context, bag.box, wait=0.75)
                return True
        if not self.shop_bought_token:
            token_box = self._shop_item_card(
                context,
                image,
                ODYSSEY_SHOP_TOKEN_TEMPLATE,
                ODYSSEY_SHOP_TOKEN_ROI,
                ODYSSEY_SHOP_TOKEN_OFFSET,
            )
            if token_box is not None:
                self.shop_pending = "token"
                self._log("INFO", "购买吕布信物")
                self._click(context, token_box, wait=0.75)
                return True
            token = self._find_contains(items, "吕布信物")
            if token is not None:
                self.shop_pending = "token"
                self._log("INFO", "购买吕布信物")
                self._click(context, token.box, wait=0.75)
                return True
        self._log("INFO", "离开商店")
        self.shop_exit_pending = True
        self._click(context, [1208, 75, 34, 28], wait=0.75)
        return True

    def _battle_menu(self, context: Any, image: Any, items: list[TextItem]) -> bool:
        # 已经在自动战斗里：不点任何东西，等战斗自己结束。
        if self._has(items, "取消托管") or self._has(items, "离开中"):
            time.sleep(0.75)
            return False
        menu_open = any(self._find_exact(items, label) is not None for label in ("装束", "好友", "收藏", "任务", "设置"))
        if menu_open:
            self._log("INFO", "开启战斗托管")
            # 右侧「托管」按钮位置固定（1280x720 基准），文字识别对竖排按钮不稳定。
            self._click(context, [1227, 155, 20, 24], wait=0.75)
            return True
        # 托管按钮在右上角菜单里；菜单未打开时先点右上角的十字菜单。
        self._log("INFO", "打开战斗菜单查找托管")
        self._click(context, [BATTLE_MENU_POINT[0] - 10, BATTLE_MENU_POINT[1] - 10, 20, 20], wait=0.65)
        return True

    def _daily_modal(self, items: list[TextItem]) -> bool:
        return self._has(items, "今日登录不再提示") or self._has(items, "是否消耗军令状")

    def _daily_panel(self, items: list[TextItem]) -> bool:
        return (
            self._has(items, "每日04:00更新")
            or (self._has(items, "成就") and self._has(items, "任务"))
            or (self._has(items, "领取奖励") and self._has(items, "任务"))
        )

    def _daily_refresh_button(self, items: list[TextItem]) -> TextItem | None:
        if not self.daily_skips:
            return None
        refresh_buttons = [
            item
            for item in items
            if "刷新" in item.text
            and "任务" not in item.text
            and "每日" not in item.text
            and "04:00" not in item.text
        ]
        if not refresh_buttons:
            return None

        targets: list[TextItem] = []
        for item in items:
            if any(desc in item.text for desc in self.daily_skips):
                targets.append(item)
        if not targets and self.daily_tails:
            for item in items:
                text = item.text.strip()
                if len(text) == 4 and text[-1] in self.daily_tails:
                    targets.append(item)
        if not targets:
            return None

        best: TextItem | None = None
        best_score = 1e9
        for target in targets:
            tx = target.box[0] + target.box[2] / 2
            ty = target.box[1] + target.box[3] / 2
            for button in refresh_buttons:
                bx = button.box[0] + button.box[2] / 2
                by = button.box[1] + button.box[3] / 2
                if by <= ty or by - ty > 320:
                    continue
                if abs(bx - tx) > 180:
                    continue
                score = abs(bx - tx) + (by - ty)
                if score < best_score:
                    best = button
                    best_score = score
        return best

    def _handle_daily_panel(self, context: Any, items: list[TextItem]) -> bool:
        if self._daily_modal(items):
            confirm = self._find_exact(items, "确定") or self._find_contains(items, "确定")
            if confirm is not None:
                self.daily_stage = "panel"
                self.daily_stage_at = time.time()
                self._log("INFO", "确认刷新任务")
                self._click(context, confirm.box, wait=1.0)
                return True
            time.sleep(0.4)
            return True
        if not self._daily_panel(items):
            return False

        claim = self._find_exact(items, "领取奖励")
        if claim is not None:
            self._log("INFO", "领取日常任务奖励")
            self._click(context, claim.box, wait=1.05)
            return True

        button = self._daily_refresh_button(items)
        if button is not None and self.daily_refresh_count < 12:
            self.daily_refresh_count += 1
            self.daily_stage = "confirm"
            self.daily_stage_at = time.time()
            self._log("INFO", f"刷新日常任务（第 {self.daily_refresh_count} 次）")
            self._click(context, button.box, wait=0.4)
            return True

        self._log("INFO", "退出日常任务面板")
        self._click(context, DAILY_BACK_BUTTON, wait=0.4)
        self.daily_done = True
        self.daily_stage = ""
        return True

    # ------------------------------------------------------------------ 主循环

    def step(self, context: Any, image: Any) -> None:
        if self.done:
            return
        items = ocr_items(context, image)
        if not items:
            time.sleep(0.5)
            return
        texts = [item.text for item in items]
        has = lambda key: any(key in text for text in texts)  # noqa: E731
        # 战斗画面里也会出现提示文字（如“交换座位”“战役”），不能被当事件/主页导航点击。
        is_battle = (
            has("取消托管")
            or has("离开中")
            or (has("距离") and has("整理"))
            or bool(re.search(r"第\s*\d+\s*轮", " ".join(texts)))
        )

        if self._engine_kind == "odyssey":
            daily_panel = self.daily_enabled and not self.daily_done and self._daily_panel(items)
            daily_modal = self.daily_enabled and not self.daily_done and self._daily_modal(items)
            if daily_panel or daily_modal:
                if daily_panel and not daily_modal:
                    self.daily_stage = "panel"
                self._handle_daily_panel(context, items)
                return
            if self.daily_enabled and not self.daily_done:
                if self.daily_stage == "opening":
                    if time.time() - self.daily_stage_at > 3.0:
                        self.daily_stage = ""
                    else:
                        time.sleep(0.5)
                        return
                if self.daily_stage in ("panel", "confirm"):
                    if time.time() - self.daily_stage_at > 2.0:
                        self.daily_done = True
                        self.daily_stage = ""
                    else:
                        time.sleep(0.4)
                        return

        # 源码「属性变化」节点：即使地图/战斗按钮仍露在背景里，也必须先点掉属性页。
        if self._has(items, "武将技能") or self._has(items, "武将信息"):
            if is_battle:
                self._once("attribute_screen", "INFO", "检测到战斗技能浮层，点击右侧空白继续")
                self._click(context, ODYSSEY_BLANK_DISMISS_BOX, wait=0.65)
            else:
                self._once("attribute_screen", "INFO", "检测到武将技能/属性变化页，点击中间继续")
                self._click(context, ODYSSEY_ATTRIBUTE_BOX, wait=0.65)
            return

        # 源码弹窗处理：奖励弹窗先于主页/地图判断。
        # 源码「弹窗处理」点击「恭喜获得」标题上方 20px；邀请弹窗点「忽略」。
        reward_popup = self._find_exact(items, "恭喜获得") or self._find_contains(items, "恭喜获得")
        if reward_popup is not None:
            self._log("INFO", "关闭获得奖励弹窗")
            self._click(context, _offset_box(reward_popup.box, (0, -20, 0, 0)), wait=0.65)
            return
        ignore_popup = self._find_exact(items, "忽略")
        if ignore_popup is not None:
            self._log("INFO", "关闭邀请弹窗")
            self._click(context, ignore_popup.box, wait=0.65)
            return
        if self._find_contains(items, "点击空白") is not None:
            self._log("INFO", "关闭提示（点击空白处）")
            self._click(context, [780, 569, 301, 86], wait=0.65)
            return

        # 源码「偶遇朏朏」节点先于普通赠礼详情页判断；它虽然显示「请选择一项赠礼」，
        # 实际是“我来帮你 / 讨价还价 / 快睡午觉”的三选一事件，不是赠礼奖励面板。
        if not is_battle and (
            self._has(items, "偶遇朏朏") or any(self._has(items, label) for label in ODYSSEY_FUFU_OPTIONS)
        ):
            if self._special_event(context, image, items):
                return
            time.sleep(0.5)
            return

        # 源码「十常侍」事件同样显示“请选择一项蛊惑”，也必须先于通用赠礼详情判断。
        # 默认 fight_shichangshi 为真时，源码在「十常侍的蛊惑战斗」中点击
        # [241,296,130,99]；关闭时才选择具体的蛊惑选项。
        if not is_battle and (
            self._has(items, "十二阉人")
            or self._has(items, "十常侍的蛊惑")
            or self._has(items, "请选择一项蛊惑")
        ):
            if self._special_event(context, image, items):
                return
            time.sleep(0.5)
            return

        is_selection = has("接受谁")
        is_general_select = has("武将选择") or (
            has("搜索") and (has("全部") or has("请输入文字"))
        )
        is_detail = not is_selection and not is_general_select and (has("选择一项") or has("一项赠礼"))
        is_map = not is_selection and not is_general_select and not is_detail and (
            has("当前挑战") or (has("千里单骑") and has("结束挑战") and has("休息"))
        )
        is_home = (
            not is_selection and not is_general_select and not is_detail and not is_map
            and has("千里单骑") and (has("继续挑战") or has("开始挑战") or has("千里开局"))
        )
        shop_confirm_visible = False
        if self.shop_active or self.shop_pending:
            try:
                shop_confirm_visible = bool(
                    template_boxes(
                        context,
                        image,
                        ODYSSEY_SHOP_CONFIRM_TEMPLATE,
                        roi=ODYSSEY_SHOP_CONFIRM_ROI,
                        threshold=0.5,
                    )
                )
            except Exception:  # noqa: BLE001
                shop_confirm_visible = False
        is_purchase = (
            not is_selection
            and not is_general_select
            and not is_detail
            and not is_map
            and not is_home
            and self._find_exact(items, "取消") is not None
            and (
                (has("购买") and (has("行囊") or has("限购") or has("吕布信物")))
                or has("确认购买")
                or shop_confirm_visible
            )
        )
        is_shop = (
            not is_selection and not is_general_select and not is_detail and not is_map and not is_home and not is_purchase
            and (
                has("信物专区")
                or has("武将牌专区")
                or (has("武将牌") and (has("行囊") or has("吕布信物")))
            )
        )

        if (
            not is_home
            and not is_selection
            and not is_general_select
            and not is_detail
            and not is_map
            and not self.new_challenge_preparing
        ):
            self.seen_challenge = True
            self.started = True

        shop_here = is_purchase or is_shop
        if shop_here and not self.shop_active:
            self.shop_active = True
            self.shop_bought = False
            self.shop_bought_token = False
            self.shop_pending = ""
        elif not shop_here and self.shop_active:
            self.shop_active = False
            self.shop_pending = ""

        screen = (
            "general_select" if is_general_select else
            "selection" if is_selection else
            "detail" if is_detail else
            "map" if is_map else
            "home" if is_home else
            "other"
        )
        if screen != "map" and self.last_screen == "map":
            self.map_tried.clear()
            self.map_selected = None
        if screen == "map" and self.last_screen != "map":
            self.map_entered_at = time.time()
            self.map_tried.clear()
            self.map_selected = None
        if self.gift_pending and self.gift_pending.get("clicked") and screen not in ("selection", "detail"):
            self.gift_pending = None
        self.last_screen = screen

        if is_general_select:
            self._handle_general_select(context, image, items)
            return
        if is_selection:
            self._handle_gift_selection(context, image)
            return
        if is_detail:
            self._handle_gift_detail(context, image)
            return
        if is_map:
            self._handle_map(context, image, items)
            return
        if is_home:
            continue_btn = self._find_contains(items, "继续挑战")
            if continue_btn is not None:
                if time.time() - self._continue_clicked_at < 2.5:
                    time.sleep(0.6)
                    return
                self.started = True
                self._continue_clicked_at = time.time()
                self._log("INFO", "继续当前千里挑战")
                self._click(context, continue_btn.box, wait=1.0)
            else:
                if self.started and self.seen_challenge:
                    self._log("INFO", "上一局已回到主页，自动开始下一局")
                    self._reset_for_next_run()
                selected = self.general_selected or self._general_attr_visible(context, image, items)
                if selected:
                    if (
                        self.new_challenge_phase == "starting"
                        and time.time() - self.new_challenge_action_at < 2.5
                    ):
                        time.sleep(0.5)
                        return
                    start_btn = self._start_button_item(items)
                    start_box = start_btn.box if start_btn is not None else list(ODYSSEY_START_BUTTON_ROI)
                    if start_btn is None:
                        self._log("WARN", "新开局：主页开始挑战按钮 OCR 未命中，使用固定区域")
                    self._log("INFO", f"新开局：点击开始挑战（武将：{self.pick_general}）")
                    self._click(context, start_box, wait=1.0)
                    self.started = True
                    self.new_challenge_phase = "starting"
                    self.new_challenge_action_at = time.time()
                    self.new_challenge_preparing = False
                    self.general_selected = False
                    self.gift_pending = None
                    self.gift_claimed = {"cat1": set(), "cat2": set(), "cat3": set()}
                else:
                    if (
                        self.new_challenge_phase == "opening_selector"
                        and time.time() - self.new_challenge_action_at < 1.5
                    ):
                        time.sleep(0.4)
                        return
                    self._log("INFO", "新开局：点击选择武将入口")
                    self._click(context, ODYSSEY_START_CARD_BOX, wait=0.85)
                    self.new_challenge_phase = "opening_selector"
                    self.new_challenge_action_at = time.time()
                    self.new_challenge_preparing = True
            return

        # 「是否结束购买？」是离开商店时的二次确认；背景里仍有商店字样，
        # 必须先于普通商店/购买弹窗判断，否则会在商店和取消之间来回切。
        if self._has(items, "结束购买"):
            confirm = self._find_exact(items, "确认") or self._find_exact(items, "确定")
            if confirm is not None:
                self.shop_exit_pending = False
                self._log("INFO", "确认结束购买并离开商店")
                self._click(context, confirm.box, wait=0.75)
                return

        if self.shop_exit_pending and not is_purchase:
            confirm = self._find_exact(items, "确认") or self._find_exact(items, "确定")
            if confirm is not None:
                self.shop_exit_pending = False
                self._log("INFO", "确认离开商店")
                self._click(context, confirm.box, wait=0.75)
                return
            if not is_shop:
                self.shop_exit_pending = False

        if is_purchase:
            if not self._handle_purchase(context, image, items):
                time.sleep(0.6)
            return
        if is_shop:
            if not self._handle_shop(context, image, items):
                time.sleep(0.6)
            return

        if not is_battle and self._special_event(context, image, items):
            return

        # 通用推进按钮：这些按钮出现时先处理，避免被后面的战斗规则抢走。
        if self._has(items, "开始对局"):
            button = self._find_exact(items, "开始对局") or self._find_contains(items, "开始对局")
            if button is not None:
                self.in_event = False
                self._log("INFO", "开始对局")
                self._click(context, button.box, wait=0.85)
                return

        if self._has(items, "初始手牌"):
            cancel = self._find_exact(items, "取消")
            if cancel is not None:
                self._log("INFO", "保留初始手牌")
                self._click(context, cancel.box, wait=0.65)
                return

        dismiss = self._find_contains(items, "点击空白")
        if dismiss is not None:
            self._log("INFO", "关闭结算提示")
            self._click(context, dismiss.box, wait=0.75)
            return

        next_btn = self._find_exact(items, "下一步")
        if next_btn is not None:
            self._log("INFO", "下一步")
            self._click(context, next_btn.box, wait=0.75)
            return

        if self._has(items, "本局战绩"):
            confirm = self._find_exact(items, "确定")
            if confirm is not None:
                self._log("INFO", "确认本局战绩")
                self._click(context, confirm.box, wait=0.85)
                return

        if not is_battle and self.in_event and self._event_option(context, image):
            return

        if self.in_event:
            confirm = self._find_exact(items, "确认")
            if confirm is not None:
                self._log("INFO", "确认事件结果")
                self._click(context, confirm.box, wait=0.75)
                return

        claim = self._find_exact(items, "领取奖励")
        if claim is not None:
            self._log("INFO", "领取奖励")
            self._click(context, claim.box, wait=0.75)
            return

        # 战斗界面：打开菜单 -> 托管；已经在托管则等待。
        if is_battle:
            if self._engine_kind == "odyssey" and self.daily_enabled and not self.daily_done and not self.daily_stage:
                menu_open = any(
                    self._find_exact(items, label) is not None
                    for label in ("装束", "好友", "收藏", "任务", "设置")
                )
                if menu_open:
                    self.daily_stage = "opening"
                    self.daily_stage_at = time.time()
                    self._log("INFO", "打开日常任务面板")
                    self._click(context, DAILY_TASK_ICON, wait=0.85)
                    return
            self._battle_menu(context, image, items)
            return

        if not is_battle and self._game_main_navigation(context, image, items):
            return

        unknown_key = "|".join(sorted(text.strip() for text in texts if text.strip()))[:160]
        if unknown_key != self.unknown_key:
            self.unknown_key = unknown_key
            self.unknown_since = time.time()
            self.unknown_blank_clicks = 0
            if unknown_key not in self.unknown_logged:
                self.unknown_logged.add(unknown_key)
                self._log("WARN", f"未识别当前画面，等待：{unknown_key}")
        elif time.time() - self.unknown_since >= 1.2 and self.unknown_blank_clicks < 3:
            self.unknown_blank_clicks += 1
            self.unknown_since = time.time()
            count = self.unknown_blank_clicks
            self._log("INFO", f"未知画面持续，点击空白处尝试关闭（{count}/3）")
            self._click(context, ODYSSEY_BLANK_DISMISS_BOX, wait=0.6)
            self.unknown_key = unknown_key
            self.unknown_blank_clicks = count
            return
        time.sleep(0.7)


class OdysseyStepAction(CustomAction):
    def __init__(self, session: "Session"):
        super().__init__()
        self.session = session

    def run(self, context, argv: CustomAction.RunArg) -> bool:
        try:
            engine = self.session.run_data.get(ENGINE_KEY)
            if not isinstance(engine, OdysseyStepEngine) or getattr(engine, "_engine_kind", "odyssey") != "odyssey":
                engine = OdysseyStepEngine(self.session)
                self.session.run_data[ENGINE_KEY] = engine
            job = context.tasker.controller.post_screencap()
            deadline = time.time() + 5
            while time.time() < deadline:
                if job.done:
                    break
                time.sleep(0.02)
            image = job.get() if job.done and job.succeeded else None
            if image is None or not getattr(image, "size", 0):
                time.sleep(0.5)
                return True
            engine.step(context, image)
        except Exception as exc:  # noqa: BLE001
            self.session.log("ERROR", f"[Odyssey] 步骤异常：{exc}")
            time.sleep(0.8)
        return True


class OdysseyDoneRecognition(CustomRecognition):
    def __init__(self, session: "Session"):
        super().__init__()
        self.session = session

    def analyze(self, context, argv: CustomRecognition.AnalyzeArg):
        engine = self.session.run_data.get(ENGINE_KEY)
        if isinstance(engine, OdysseyStepEngine) and engine.done:
            return self.AnalyzeResult(box=(0, 0, 1, 1), detail={"reason": engine.finished_reason})
        return None
