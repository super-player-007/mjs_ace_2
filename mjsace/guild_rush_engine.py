"""公会战速刷的屏幕推进引擎。

按旧版「公会战速刷.json」的主循环实现：房间选城、出征、亲率确认、
战斗托管、攻守结算、取消分配赤玉、换城再打。建房、宠物和屏蔽规则
等入口步骤随后继续补齐；当前先在已有房间/已选好城池时使用。
"""

from __future__ import annotations

import re
import time
from typing import Any, TYPE_CHECKING

from maa.custom_action import CustomAction

from .odyssey_engine import ENGINE_KEY, OdysseyStepEngine
from .vision import TextItem, ocr_items

if TYPE_CHECKING:
    from .session import Session

# 1280x720 逻辑坐标。按本工程实机截图核对过。
CITY_ROW_Y = (234, 293, 351, 408, 465)
CITY_ROW_X = 520
CITY_TARGET_POINT = (720, 544)
CITY_CLOSE_POINT = (1060, 132)
CITY_REFRESH_POINT = (1032, 527)
QINSHUAI_POINT = (400, 416)
JADE_CLOSE_POINT = (1058, 137)
BOT_POINT = (1192, 150)
PET_TAB_POINTS = {2: (288, 256), 3: (288, 308)}
PET_ICON_POINTS = (
    (436, 226),
    (509, 226),
    (582, 226),
    (651, 226),
    (720, 226),
    (436, 285),
    (509, 285),
    (582, 285),
    (651, 285),
    (720, 285),
)
PET_NAME_ROI = (865, 171, 138, 38)
# 配置的宠物在当前账号里不存在时，两个座位使用不同的可见宠物兜底。
PET_FALLBACK_INDEX = {2: 0, 3: 1}
# 公会战选将页：复用龚行天罚的三张亲率牌分配顺序（中、右、左）。
GUILD_PANEL_CARDS = {
    "left": (490, 261),
    "middle": (642, 260),
    "right": (826, 260),
}
GUILD_RECOMMEND_BUTTONS = {
    "middle": (660, 444),
    "right": (1022, 444),
}
DEFENSE_PANEL_ROI = (600, 260, 420, 112)
PLAYER_NAME_ROI = (674, 466, 159, 48)
CITY_PROTECTED_TOAST_ROI = (555, 167, 172, 71)
GUILD_EXIT_POINT = (1224, 84)
HOME_CAMPAIGN_POINT = (976, 392)


def _split_names(raw: Any) -> list[str]:
    text = str(raw or "").strip()
    if not text:
        return []
    return [part.strip() for part in re.split(r"[,，;；\s]+", text) if part.strip()]


def _parse_combo_schemes(raw: Any) -> list[list[str]]:
    text = str(raw or "").strip().strip('[]"').strip()
    if not text or "{" in text:
        return []
    schemes: list[list[str]] = []
    for combo in re.split(r"[;；]", text):
        members = [part.strip().strip('[]"').strip() for part in re.split(r"[,，]", combo)]
        members = [part for part in members if part]
        if members:
            schemes.append(members)
    return schemes


def _name_match(name: str, text: str) -> bool:
    if not name or not text:
        return False
    if len(name) < 2:
        return name in text
    if len(text) < 2:
        return name == text
    return name in text or text in name


class GuildRushStepEngine(OdysseyStepEngine):
    def __init__(self, session: "Session"):
        super().__init__(session)
        self._engine_kind = "guild_rush"
        self.auto_loop = bool(self.values.get("auto_loop", True))
        try:
            self.attack_count = max(1, int(self.values.get("attack_count", 3) or 3))
        except (TypeError, ValueError):
            self.attack_count = 3
        try:
            self.refresh_limit = max(0, int(self.values.get("refresh_count", 1) or 0))
        except (TypeError, ValueError):
            self.refresh_limit = 0
        self.attacks_done = 0
        self.refresh_used = 0
        self.attack_pending = False
        self.finish_when_room = False
        self.general_panel_open = False
        self.general_phase = ""
        self.general_phase_at = 0.0
        self.city_closing = False
        self.city_modal_active = False
        self.city_phase = ""
        self.city_check_row: int | None = None
        self.city_check_name = ""
        self.city_rejected: set[int] = set()
        self.city_rejected_names: set[str] = set()
        self.city_page = 0
        self.force_city_change = False
        self.attack_check_until = 0.0
        self.after_battle = False
        self.current_target_name = ""
        self.skip_generals = _split_names(self.values.get("skip_generals"))
        self.skip_players = _split_names(self.values.get("skip_players"))
        self.skip_combos = _parse_combo_schemes(self.values.get("skip_combos"))
        self.double_rations = bool(self.values.get("double_rations", True))
        self.rations_set = False
        self.switch_to_odyssey = bool(self.values.get("switch_to_odyssey", False))
        self.switch_time = str(self.values.get("switch_time", "22:50") or "22:50")
        self.switch_stage = ""
        self.switch_action_at = 0.0
        self.room_password = str(self.values.get("room_password", "") or "")
        self.password_entered = False
        self.pet_targets: list[tuple[int, str]] = []
        if bool(self.values.get("pet2_enabled", True)):
            name = str(self.values.get("pet2_nickname") or self.values.get("pet2_name") or "混沌")
            self.pet_targets.append((2, name))
        if bool(self.values.get("pet3_enabled", True)):
            name = str(self.values.get("pet3_nickname") or self.values.get("pet3_name") or "相柳")
            self.pet_targets.append((3, name))
        self.pets_done = not self.pet_targets
        self.pet_index = 0
        self.pet_phase = ""
        self.pet_scan_index = 0
        self.pet_fallback_used = False

    def _log(self, level: str, text: str) -> None:
        self.session.log(level, f"[GuildRush] {text}")

    def _is_lobby(self, items: list[TextItem]) -> bool:
        return self._has(items, "创建房间") and (
            self._has(items, "查找房间") or self._has(items, "快速加入")
        )

    def _is_create_dialog(self, items: list[TextItem]) -> bool:
        return self._has(items, "房间密码") and self._has(items, "创建房间") and (
            self._has(items, "房间名称") or self._has(items, "请输入")
        )

    def _is_pet_picker(self, items: list[TextItem]) -> bool:
        return self._has(items, "命盘等级") and (
            self._has(items, "一号位") or self._has(items, "二号位") or self._has(items, "三号位")
        )

    def _is_pet_prompt(self, items: list[TextItem]) -> bool:
        return (
            self._has(items, "派驻给其他武将")
            or self._has(items, "替换给当前武将")
            or (self._has(items, "重复") and self._has(items, "替换"))
        )

    def _is_guild_page(self, items: list[TextItem]) -> bool:
        return self._has(items, "我的公会") or (
            self._has(items, "成员") and self._has(items, "山河争锋")
        )

    def _is_home(self, items: list[TextItem]) -> bool:
        return self._has(items, "战役") and (
            self._has(items, "竞技") or self._has(items, "煮酒")
        )

    def _is_campaign(self, items: list[TextItem]) -> bool:
        return self._has(items, "千里单骑") and any(
            self._has(items, label) for label in ("龚行天罚", "武侯讲武", "山河争锋")
        )

    def _is_odyssey_home(self, items: list[TextItem]) -> bool:
        return self._has(items, "千里单骑") and any(
            self._has(items, label) for label in ("继续挑战", "开始挑战", "千里开局")
        )

    def _switch_time_reached(self) -> bool:
        try:
            target_h, target_m = (int(part) for part in self.switch_time.split(":", 1))
            now = time.strftime("%H:%M")
            now_h, now_m = (int(part) for part in now.split(":", 1))
        except (TypeError, ValueError):
            return False
        return (now_h, now_m) >= (target_h, target_m)

    def _handle_odyssey_switch(self, context: Any, items: list[TextItem]) -> bool:
        if not self.switch_to_odyssey:
            return False
        if not self.switch_stage:
            if not self._switch_time_reached():
                return False
            if not (
                self._is_odyssey_home(items)
                or self._is_room(items)
                or self._is_campaign(items)
                or self._is_home(items)
                or self._is_lobby(items)
                or self._is_guild_page(items)
            ):
                return False
            self.switch_stage = "route"
        if time.time() - self.switch_action_at < 1.5:
            time.sleep(0.3)
            return True
        if self._is_odyssey_home(items):
            self._finish("已到切换时间并进入千里单骑")
            return True
        if self._is_room(items):
            self._log("INFO", "到切换时间，退出公会战房间")
            self._click(context, [*GUILD_EXIT_POINT, 1, 1], wait=1.0)
            self.switch_action_at = time.time()
            return True
        if self._is_campaign(items):
            entry = self._find_contains(items, "千里单骑")
            if entry is not None:
                self._log("INFO", "点击千里单骑")
                self._click(context, entry.box, wait=1.3)
                self.switch_action_at = time.time()
                return True
            return False
        if self._is_home(items):
            self._log("INFO", "打开战役菜单")
            self._click(context, [*HOME_CAMPAIGN_POINT, 1, 1], wait=1.0)
            self.switch_action_at = time.time()
            return True
        if self._is_lobby(items) or self._is_guild_page(items):
            self._log("INFO", "退出当前公会页面")
            self._click(context, [*GUILD_EXIT_POINT, 1, 1], wait=1.0)
            self.switch_action_at = time.time()
            return True
        return False

    def _find_bottom(self, items: list[TextItem], label: str) -> TextItem | None:
        matches = [item for item in items if item.text.strip() == label]
        if not matches:
            matches = [item for item in items if label in item.text]
        if not matches:
            return None
        return max(matches, key=lambda item: item.box[1] + item.box[3] / 2)

    def _post_input_text(self, context: Any, text: str) -> None:
        try:
            job = context.tasker.controller.post_input_text(text)
            deadline = time.time() + 4
            while time.time() < deadline:
                if getattr(job, "done", True):
                    break
                time.sleep(0.02)
        except Exception as exc:  # noqa: BLE001
            self._log("WARN", f"输入房间密码失败：{exc}")
        time.sleep(0.4)

    def _handle_lobby(self, context: Any, items: list[TextItem]) -> None:
        button = self._find_exact(items, "创建房间") or self._find_contains(items, "创建房间")
        if button is not None:
            self._log("INFO", "创建公会战房间")
            self._click(context, button.box, wait=1.0)
        else:
            time.sleep(0.5)

    def _handle_create_dialog(self, context: Any, items: list[TextItem]) -> None:
        if self.room_password and not self.password_entered:
            field = self._find_contains(items, "请输入")
            if field is not None:
                self._click(context, field.box, wait=0.4)
                self._post_input_text(context, self.room_password)
                self.password_entered = True
                self._log("INFO", "已填写房间密码")
                return
            # 同一个客户端会记住上次输入的密码；输入框没有占位文字时沿用现有内容。
            self.password_entered = True
            self._log("INFO", "房间密码栏已有内容，使用现有密码")
        matches = [
            item
            for item in items
            if item.text.strip() == "创建房间"
            and item.box[1] + item.box[3] / 2 < 600
        ]
        button = max(matches, key=lambda item: item.box[1] + item.box[3] / 2) if matches else None
        if button is not None:
            self._log("INFO", "确认创建公会战房间")
            self._click(context, button.box, wait=1.2)
        else:
            time.sleep(0.5)

    def _handle_pet_picker(self, context: Any, image: Any, items: list[TextItem]) -> None:
        if self._is_pet_prompt(items):
            confirm = self._find_exact(items, "确定") or self._find_contains(items, "确定")
            if confirm is not None:
                self._log("INFO", "确认替换已被派驻的宠物")
                self._click(context, confirm.box, wait=0.9)
            else:
                time.sleep(0.4)
            return
        if self.pet_index >= len(self.pet_targets):
            self._log("INFO", "关闭更换伙伴面板")
            self._click(context, [*CITY_CLOSE_POINT, 1, 1], wait=0.8)
            self.pets_done = True
            self.pet_phase = ""
            return
        seat, target = self.pet_targets[self.pet_index]
        if self.pet_phase == "":
            self._log("INFO", f"选择 {seat} 号位宠物：{target}")
            self._click(context, [*PET_TAB_POINTS[seat], 1, 1], wait=0.45)
            self.pet_phase = "scan"
            self.pet_scan_index = 0
            self.pet_fallback_used = False
            return
        if self.pet_phase == "scan":
            if self.pet_scan_index >= len(PET_ICON_POINTS):
                if not self.pet_fallback_used:
                    self.pet_fallback_used = True
                    fallback = PET_FALLBACK_INDEX.get(seat, 0)
                    self._log("WARN", f"未找到宠物 {target}，改用第 {fallback + 1} 个宠物兜底")
                    self._click(context, [*PET_ICON_POINTS[fallback], 1, 1], wait=0.5)
                    self.pet_phase = "replace"
                    return
                self._log("WARN", f"未找到宠物 {target}，跳过 {seat} 号位")
                self.pet_index += 1
                self.pet_phase = ""
                return
            index = self.pet_scan_index
            self.pet_scan_index += 1
            self._click(context, [*PET_ICON_POINTS[index], 1, 1], wait=0.35)
            self.pet_phase = "read"
            return
        if self.pet_phase == "read":
            names = ocr_items(context, image, roi=PET_NAME_ROI)
            current = max((item.text.strip() for item in names if item.text.strip()), key=len, default="")
            if current and (target in current or current in target):
                self._log("INFO", f"选中宠物：{current}")
                self.pet_phase = "replace"
            else:
                self.pet_phase = "scan"
            return
        if self.pet_phase == "replace":
            replace = (
                self._find_exact(items, "替换")
                or self._find_exact(items, "确定")
                or self._find_contains(items, "替换")
            )
            if replace is not None:
                self._log("INFO", f"替换 {seat} 号位宠物")
                self._click(context, replace.box, wait=0.9)
                self.pet_phase = "replace_wait"
            else:
                time.sleep(0.4)
            return
        if self.pet_phase == "replace_wait":
            self._log("INFO", f"{seat} 号位宠物已设置")
            self.pet_index += 1
            self.pet_phase = ""
            self.pet_fallback_used = False
            return
        time.sleep(0.4)

    def _is_city_modal(self, items: list[TextItem]) -> bool:
        return self._has(items, "设为目标") and self._has(items, "选择城池")

    def _is_general_screen(self, items: list[TextItem]) -> bool:
        return self._has(items, "武将选择") or self._has(items, "请选择本局要使用的武将")

    def _is_jade_modal(self, items: list[TextItem]) -> bool:
        return self._has(items, "赤玉分配")

    def _is_room(self, items: list[TextItem]) -> bool:
        return self._has(items, "出征")

    def _battle_finished(self, items: list[TextItem]) -> bool:
        return any(
            self._has(items, label)
            for label in (
                "完胜",
                "惜败",
                "攻方胜利",
                "守方胜利",
                "攻方失败",
                "守方失败",
                "本局战绩",
            )
        )

    def _available_rows(self, items: list[TextItem]) -> list[int]:
        marked: set[int] = set()
        names: dict[int, str] = {}
        for index in range(len(CITY_ROW_Y)):
            name = self._row_name(items, index)
            if name:
                names[index] = name
        for item in items:
            if "已成功掠夺" not in item.text:
                continue
            cy = item.box[1] + item.box[3] / 2
            nearest = min(range(len(CITY_ROW_Y)), key=lambda index: abs(CITY_ROW_Y[index] - cy))
            if abs(CITY_ROW_Y[nearest] - cy) <= 60:
                marked.add(nearest)
        rows: list[int] = []
        for index in range(len(CITY_ROW_Y)):
            if index in marked or index in self.city_rejected:
                continue
            if names.get(index) and names[index] in self.city_rejected_names:
                continue
            if self.current_target_name and names.get(index) == self.current_target_name:
                # 失败/胜利后旧目标还在列表里；换城时避开它，否则“设为目标”是不可点的。
                continue
            rows.append(index)
        return rows

    def _swipe_city(self, context: Any, *, up: bool) -> None:
        start, end = ((470, 470), (470, 210)) if up else ((470, 210), (470, 470))
        try:
            job = context.tasker.controller.post_swipe(start[0], start[1], end[0], end[1], 250)
            deadline = time.time() + 4
            while time.time() < deadline:
                if getattr(job, "done", True):
                    break
                time.sleep(0.02)
        except Exception as exc:  # noqa: BLE001
            self._log("WARN", f"滑动城池列表失败：{exc}")
        time.sleep(1.0)

    def _row_name(self, items: list[TextItem], index: int) -> str:
        row_y = CITY_ROW_Y[index]
        candidates: list[str] = []
        for item in items:
            text = item.text.strip()
            if not text:
                continue
            cx = item.box[0] + item.box[2] / 2
            cy = item.box[1] + item.box[3] / 2
            if abs(cy - row_y) > 32 or not (430 <= cx <= 540):
                continue
            if any(ch.isdigit() for ch in text):
                continue
            if any(word in text for word in ("已成功掠夺", "城池", "目标", "级", "万", "房间")):
                continue
            candidates.append(text)
        return max(candidates, key=len) if candidates else ""

    def _remember_room_target(self, items: list[TextItem]) -> None:
        candidates: list[str] = []
        for item in items:
            text = item.text.strip()
            if not text:
                continue
            cx = item.box[0] + item.box[2] / 2
            cy = item.box[1] + item.box[3] / 2
            if not (300 <= cx <= 440 and 360 <= cy <= 395):
                continue
            if any(ch.isdigit() for ch in text):
                continue
            if any(word in text for word in ("敌方城池", "请选择", "目标", "城池")):
                continue
            candidates.append(text)
        if candidates:
            self.current_target_name = max(candidates, key=len)

    def _city_blocked_reason(self, context: Any, image: Any, items: list[TextItem]) -> str:
        if self._has(items, "保护期"):
            return "城池保护期"
        if not (self.skip_players or self.skip_generals or self.skip_combos):
            return ""
        if self.skip_players:
            player_items = ocr_items(context, image, roi=PLAYER_NAME_ROI)
            player = "".join(item.text.strip() for item in player_items)
            for name in self.skip_players:
                if _name_match(name, player):
                    return f"屏蔽玩家 {name}"
        defender_items = ocr_items(context, image, roi=DEFENSE_PANEL_ROI)
        defenders = "".join(item.text.strip() for item in defender_items)
        for name in self.skip_generals:
            if _name_match(name, defenders):
                return f"屏蔽武将 {name}"
        for combo in self.skip_combos:
            if combo and all(_name_match(member, defenders) for member in combo):
                return f"屏蔽组合将 {'+'.join(combo)}"
        return ""

    def _handle_city(self, context: Any, image: Any, items: list[TextItem]) -> None:
        if self.city_closing:
            self._log("INFO", "关闭选择城池面板")
            self._click(context, [*CITY_CLOSE_POINT, 1, 1], wait=0.8)
            self.city_closing = False
            self.city_modal_active = False
            self.city_phase = ""
            return
        if not self.city_modal_active:
            self.city_modal_active = True
            self.city_phase = ""
            self.city_rejected = set()
            self.city_rejected_names = set()
            self.city_page = 0
            self.city_check_row = None
            self.city_check_name = ""
        if self.city_phase == "check":
            reason = self._city_blocked_reason(context, image, items)
            if reason:
                self._log("INFO", f"跳过城池：{reason}")
                if self.city_check_row is not None:
                    self.city_rejected.add(self.city_check_row)
                if self.city_check_name:
                    self.city_rejected_names.add(self.city_check_name)
                self.city_phase = ""
                return
            if self.city_check_name:
                self.current_target_name = self.city_check_name
            self._click(context, [*CITY_TARGET_POINT, 1, 1], wait=0.9)
            self.city_closing = True
            self.city_phase = ""
            return
        rows = self._available_rows(items)
        if not rows:
            if self.city_page == 0:
                self._log("INFO", "翻到城池列表第二页")
                self._swipe_city(context, up=True)
                self.city_page = 1
                self.city_rejected = set()
                self.city_phase = ""
                return
            if self.refresh_used < self.refresh_limit:
                self.refresh_used += 1
                self._log("INFO", f"刷新城池（第 {self.refresh_used} 次）")
                self.city_rejected = set()
                self.city_rejected_names = set()
                self.city_page = 0
                self._click(context, [*CITY_REFRESH_POINT, 1, 1], wait=1.5)
                self._swipe_city(context, up=False)
                return
            self._finish("没有可攻击的城池")
            return
        index = rows[0]
        row_y = CITY_ROW_Y[index]
        self.city_check_row = index
        self.city_check_name = self._row_name(items, index)
        self._log("INFO", f"选择第 {index + 1} 行城池{('：' + self.city_check_name) if self.city_check_name else ''}")
        self._click(context, [CITY_ROW_X, row_y, 1, 1], wait=0.5)
        self.city_phase = "check"

    def _assign_general_panel(self, context: Any) -> None:
        for card in ("middle", "right", "left"):
            self._click(context, [*GUILD_PANEL_CARDS[card], 1, 1], wait=0.8)
            recommend = GUILD_RECOMMEND_BUTTONS.get(card)
            if recommend is not None:
                self._click(context, [*recommend, 1, 1], wait=0.8)
        self._log("INFO", "亲率分配：中间→二号位、右边→三号位、左边→自己")

    def _handle_general(self, context: Any, items: list[TextItem]) -> None:
        if self.attack_pending:
            # 已点过亲率确认，等待加载进入战斗；不要因转场仍显示武将选择而重复打开面板。
            time.sleep(0.4)
            return
        confirm = self._find_exact(items, "确认") or self._find_contains(items, "确认")
        if not self.general_panel_open:
            self._log("INFO", "打开亲率武将面板")
            self._click(context, [*QINSHUAI_POINT, 1, 1], wait=0.8)
            self.general_panel_open = True
            self.general_phase = "panel"
            self.general_phase_at = time.time()
            return
        if self.general_phase == "panel":
            if confirm is None:
                if time.time() - self.general_phase_at > 3.0:
                    self.general_panel_open = False
                    self.general_phase = ""
                    self._log("WARN", "没有等到亲率面板，重试")
                else:
                    time.sleep(0.4)
                return
            self._assign_general_panel(context)
            self.general_phase = "assigned"
            self.general_phase_at = time.time()
            return
        if self.general_phase == "assigned":
            if confirm is not None:
                self._log("INFO", "确认亲率武将")
                self._click(context, confirm.box, wait=1.0)
                self.general_panel_open = False
                self.general_phase = "confirming"
                self.general_phase_at = time.time()
                self.attack_pending = True
                return
            if time.time() - self.general_phase_at > 5.0:
                self.general_phase = "confirming"
                self.general_phase_at = time.time()
            time.sleep(0.4)
            return
        time.sleep(0.4)

    def _handle_room(self, context: Any, items: list[TextItem]) -> None:
        self._remember_room_target(items)
        if self.finish_when_room and self.attacks_done >= self.attack_count:
            self._finish(f"已完成 {self.attacks_done} 次公会战")
            return
        if self.force_city_change:
            change = self._find_exact(items, "更换") or self._find_contains(items, "选择城池")
            if change is not None:
                self.force_city_change = False
                self.rations_set = False
                self._log("INFO", "打开选择城池并避开保护城池")
                self._click(context, change.box, wait=1.0)
            else:
                time.sleep(0.4)
            return
        if self._has(items, "邀请好友"):
            self._log("INFO", "点击灵智添加人机")
            self._click(context, [*BOT_POINT, 1, 1], wait=1.2)
            return
        if not self.pets_done:
            if self.pet_phase == "replace_wait":
                self.pet_index += 1
                self.pet_phase = ""
                return
            if self._has(items, "灵智"):
                partner = self._find_exact(items, "更换伙伴") or self._find_contains(items, "更换伙伴")
                if partner is not None:
                    self._log("INFO", "打开更换伙伴")
                    self._click(context, partner.box, wait=0.9)
                    return
        if self.after_battle:
            change = self._find_exact(items, "更换")
            if change is not None:
                self.after_battle = False
                self.rations_set = False
                self._log("INFO", "战斗结束后更换城池")
                self._click(context, change.box, wait=1.0)
                return
        if self._has(items, "请选择本次进攻"):
            pick = self._find_contains(items, "选择城池") or self._find_exact(items, "更换")
            if pick is not None:
                self.rations_set = False
                self._log("INFO", "打开选择城池")
                self._click(context, pick.box, wait=1.0)
                return
        if self._has(items, "已成功掠夺"):
            change = self._find_exact(items, "更换")
            if change is not None:
                self.rations_set = False
                self._log("INFO", "胜利后更换城池")
                self._click(context, change.box, wait=1.0)
                return
        if self.double_rations and not self.rations_set:
            maximum = self._find_exact(items, "最大")
            if maximum is not None:
                self.rations_set = True
                self._log("INFO", "消耗粮草切到最大")
                self._click(context, maximum.box, wait=0.6)
                return
        attack = self._find_exact(items, "出征") or self._find_contains(items, "出征")
        if attack is not None:
            self._log("INFO", "出征")
            self._click(context, attack.box, wait=1.0)
            self.attack_check_until = time.time() + 3.0
            return
        change = self._find_exact(items, "更换")
        if change is not None:
            self.rations_set = False
            self._log("INFO", "更换城池")
            self._click(context, change.box, wait=1.0)
            return
        pick = self._find_contains(items, "选择城池")
        if pick is not None:
            self.rations_set = False
            self._log("INFO", "打开选择城池")
            self._click(context, pick.box, wait=1.0)
            return
        time.sleep(0.5)

    def step(self, context: Any, image: Any) -> None:
        if self.done:
            return
        items = ocr_items(context, image)
        if not items:
            time.sleep(0.5)
            return

        if self.attack_pending and self._battle_finished(items):
            self.attack_pending = False
            self.attacks_done += 1
            self._log("OK", f"公会战结束一场（{self.attacks_done}/{self.attack_count}）")
            self.after_battle = True
            if self.attacks_done >= self.attack_count:
                if self.auto_loop:
                    self._log("INFO", f"已完成 {self.attacks_done} 次，自动开始下一轮")
                    self.attacks_done = 0
                else:
                    self.finish_when_room = True

        if self._is_jade_modal(items):
            self._log("INFO", "取消分配赤玉")
            self._click(context, [*JADE_CLOSE_POINT, 1, 1], wait=0.9)
            return

        if self._handle_odyssey_switch(context, items):
            return

        if self.finish_when_room and (
            self._is_room(items) or self._is_lobby(items) or self._is_create_dialog(items)
        ):
            self._finish(f"已完成 {self.attacks_done} 次公会战")
            return

        if self.attack_check_until:
            if self._is_general_screen(items) or time.time() > self.attack_check_until:
                self.attack_check_until = 0.0
            elif not self._is_city_modal(items) and self._is_room(items):
                toast = ocr_items(context, image, roi=CITY_PROTECTED_TOAST_ROI)
                if any("保护" in item.text for item in toast):
                    self.attack_check_until = 0.0
                    self._remember_room_target(items)
                    if self.current_target_name:
                        self.city_rejected_names.add(self.current_target_name)
                    self.force_city_change = True
                    self.rations_set = False
                    self.city_page = 0
                    self.city_rejected = set()
                    self._log("WARN", "目标城池处于保护期，换城")
                    return

        if self._is_pet_prompt(items) or self._is_pet_picker(items):
            self._handle_pet_picker(context, image, items)
            return

        if self._is_create_dialog(items):
            if self._has(items, "物品数量不足"):
                self._finish("创建房间物品不足，无法继续")
                return
            self._handle_create_dialog(context, items)
            return

        if self._is_lobby(items):
            self._handle_lobby(context, items)
            return

        if self._is_city_modal(items):
            self._handle_city(context, image, items)
            return

        if self._is_general_screen(items):
            self._handle_general(context, items)
            return

        if self._is_room(items):
            self._handle_room(context, items)
            return

        super().step(context, image)


class GuildRushStepAction(CustomAction):
    def __init__(self, session: "Session"):
        super().__init__()
        self.session = session

    def run(self, context, argv: CustomAction.RunArg) -> bool:
        try:
            engine = self.session.run_data.get(ENGINE_KEY)
            if not isinstance(engine, GuildRushStepEngine):
                engine = GuildRushStepEngine(self.session)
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
            self.session.log("ERROR", f"[GuildRush] 步骤异常：{exc}")
            time.sleep(0.8)
        return True
