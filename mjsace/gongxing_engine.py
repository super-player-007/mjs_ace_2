"""龚行天罚 / 虎牢关的屏幕推进引擎。

入口是已经建好的房间开始页（人机、宠物由房间创建者先准备好）：
开始 → 武将选择 → 亲率武将面板（中间给二号位人机、右边给三号位人机、左边自己）
→ 确认 → 战斗（复用通用战斗/托管规则）。
战斗结束回到房间后按运行次数决定继续或结束。
"""

from __future__ import annotations

import re
import time
from typing import Any, TYPE_CHECKING

from maa.custom_action import CustomAction

from .odyssey_engine import BATTLE_MENU_POINT, ENGINE_KEY, OdysseyStepEngine
from .vision import TextItem, ocr_items, template_boxes

if TYPE_CHECKING:
    from .session import Session

# 与旧版「是否亲率设置.json」一致，先点「亲率武将」打开面板（1280x720）。
QINSHUAI_BUTTON = [388, 391, 28, 25]
# 亲率面板的三张牌分别对应一号位（左）、二号位（中）、三号位（右）。
PANEL_CARDS = {
    "left": [500, 195, 45, 70],
    "middle": [636, 195, 45, 70],
    "right": [764, 195, 45, 70],
}
# “全部”用于自己加两个人机的房间；只选一个位置时用于人类队友的房间。
POINT_CARDS = {
    "全部": ("middle", "right", "left"),
    "1号位": ("left",),
    "2号位": ("middle",),
    "3号位": ("right",),
}
POINT_ALIASES = {"不点将": "全部"}
# 面板打开后，中间/右边卡片分别用页面上的“推荐给他”按钮送给二号位/三号位人机。
RECOMMEND_BUTTONS = {
    "middle": [590, 432, 60, 28],
    "right": [1018, 432, 60, 28],
}
# 旧版「长时间未胜利投降」的模板范围；它在右侧战斗菜单展开后出现。
SURRENDER_BUTTON = [1209, 221, 48, 62]
BATTLE_MENU_BOX = [BATTLE_MENU_POINT[0] - 10, BATTLE_MENU_POINT[1] - 10, 20, 20]
# 战斗菜单展开后，顶部「任务」图标与任务面板右上角返回箭头（旧版「日常任务」「退出任务」）。
DAILY_TASK_ICON = [1039, 46, 81, 85]
DAILY_BACK_BUTTON = [1202, 78, 52, 27]
# 旧版「千里刷新任务选项」的筛选依据：勾选的任务标题尾字；选项本身填写任务描述。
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
# 战斗聊天区左上角的红包图标和领取流程（逻辑坐标）。
RED_PACKET_ICON_ROI = [38, 447, 54, 41]
RED_PACKET_TITLE_ROI = [664, 239, 56, 29]
RED_PACKET_CLOSE_POINT = (864, 117)
RED_PACKET_CHAT_CLOSE_POINT = (960, 240)
GUILD_CHAT_ICON_ROI = [45, 266, 81, 57]


def _normalize_daily_desc(text: str) -> str:
    return re.sub(r"\d+", "", str(text)).replace("张", "").strip()


def _daily_tails_from_entries(entries: list[str]) -> set[str]:
    """把“要刷掉的任务”描述/尾字解析成标题尾字，兼容完整描述、片段和单字。"""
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


class GongxingStepEngine(OdysseyStepEngine):
    def __init__(self, session: "Session"):
        super().__init__(session)
        self._engine_kind = "gongxing"
        self.auto_loop = bool(self.values.get("auto_loop", True))
        self.runs = max(1, int(self.values.get("runs") or 1))
        raw_point = str(self.values.get("point_slot") or "全部")
        self.point_slot = POINT_ALIASES.get(raw_point, raw_point)
        self.room_start_clicked_at = 0.0
        self.panel_phase = ""
        self.panel_phase_at = 0.0
        self.run_pending = False
        self.battles_started = 0
        self.in_battle = False
        self.surrender_timeout = max(0, int(self.values.get("surrender_timeout") or 0))
        self.battle_started_at = 0.0
        self.surrender_stage = ""
        self.surrender_stage_at = 0.0
        self.daily_enabled = bool(self.values.get("daily_refresh", False))
        self.daily_skips = [
            str(item).strip() for item in (self.values.get("refresh_skips") or []) if str(item).strip()
        ]
        self.daily_tails = _daily_tails_from_entries(self.daily_skips)
        self.daily_done = False
        self.daily_stage = ""
        self.daily_stage_at = 0.0
        self.daily_refresh_count = 0
        self.red_packet_enabled = bool(self.values.get("red_packet", True))
        self.red_packet_active = False
        self.red_packet_battle_done = False
        self.red_packet_clicked_at = 0.0
        self.red_packet_claim_at = 0.0
        self.red_packet_attempts = 0
        self.red_packet_jumps = 0
        self.red_packets_claimed = 0

    def _log(self, level: str, text: str) -> None:
        self.session.log(level, f"[Gongxing] {text}")

    def _press_back(self, context: Any) -> None:
        try:
            job = context.tasker.controller.post_press_key(4)
            deadline = time.time() + 4
            while time.time() < deadline:
                if getattr(job, "done", True):
                    break
                time.sleep(0.02)
        except Exception as exc:  # noqa: BLE001
            self._log("WARN", f"返回键失败：{exc}")
        time.sleep(0.8)

    def _handle_red_packet_dialog(self, context: Any, image: Any, items: list[TextItem]) -> bool:
        """处理红包：聊天面板 → 全部频道 → 公会 → 点击领取 → 关闭红包 → 退出聊天。"""
        if not self.red_packet_active:
            return False
        title = ocr_items(context, image, roi=RED_PACKET_TITLE_ROI)
        if self._has(title, "红包"):
            self._click(context, [*RED_PACKET_CLOSE_POINT, 1, 1], wait=0.8)
            self.red_packet_clicked_at = time.time()
            self.red_packet_claim_at = 0.0
            self.red_packets_claimed += 1
            self._log("INFO", f"关闭红包结果框（第 {self.red_packets_claimed} 个）")
            return True
        claim = self._find_contains(items, "点击领取")
        if claim is not None:
            if time.time() - self.red_packet_claim_at < 2.5:
                time.sleep(0.4)
                return True
            self._click(context, claim.box, wait=0.8)
            self.red_packet_clicked_at = time.time()
            self.red_packet_claim_at = time.time()
            self._log("INFO", "红包：点击领取")
            return True
        all_channels = self._find_exact(items, "全部频道") or self._find_contains(items, "全部频道")
        if all_channels is not None:
            self._click(context, all_channels.box, wait=0.8)
            self.red_packet_clicked_at = time.time()
            self._log("INFO", "红包：打开聊天频道")
            return True
        channel_list = (
            self._has(items, "综合") and self._has(items, "系统") and self._has(items, "模式")
        )
        chat_content = any(
            self._has(items, label)
            for label in ("点击领取", "点击跳转", "已过期", "有福同享", "红包")
        )
        if channel_list and not chat_content:
            boxes = template_boxes(
                context,
                image,
                "guild_chat.png",
                roi=GUILD_CHAT_ICON_ROI,
                threshold=0.7,
            )
            if boxes:
                box, _score = boxes[0]
                self._click(context, [box[0] + box[2] // 2, box[1] + box[3] // 2, 1, 1], wait=0.8)
                self.red_packet_clicked_at = time.time()
                self._log("INFO", "红包：进入公会聊天")
                return True
            guild = self._find_exact(items, "公会")
            if guild is not None:
                self._click(context, guild.box, wait=0.8)
                self.red_packet_clicked_at = time.time()
                self._log("INFO", "红包：进入公会聊天")
                return True
        if channel_list or chat_content:
            jump = self._find_contains(items, "点击跳转")
            if jump is not None and self.red_packet_jumps < 3:
                self._click(context, jump.box, wait=0.8)
                self.red_packet_jumps += 1
                self.red_packet_clicked_at = time.time()
                self._log("INFO", f"红包：刷新待领取列表（第 {self.red_packet_jumps} 次）")
                return True
            self._click(context, [*RED_PACKET_CHAT_CLOSE_POINT, 1, 1], wait=0.8)
            self.red_packet_active = False
            self.red_packet_battle_done = True
            self.red_packet_claim_at = 0.0
            self._log("OK", f"离开红包聊天（本轮第 {self.red_packets_claimed} 个已处理）")
            return True
        if time.time() - self.red_packet_clicked_at > 8.0:
            self.red_packet_active = False
        return False

    @staticmethod
    def _find_start(items: list[TextItem]) -> TextItem | None:
        for label in ("开始", "准备"):
            found = next((item for item in items if item.text.strip() == label), None)
            if found is not None:
                return found
        return None

    def _start_room_battle(self, context: Any, items: list[TextItem]) -> None:
        if self.in_battle:
            self.in_battle = False
            self.run_pending = False
            self.panel_phase = ""
            if self.battles_started >= self.runs:
                if self.auto_loop:
                    self._log(
                        "INFO",
                        f"已完成 {self.battles_started} 局，自动开始下一轮",
                    )
                    self.battles_started = 0
                else:
                    self._finish(f"已完成 {self.battles_started} 局")
                    return

        # 房间页只会在战斗已经结束后出现，清理这一局的超时投降状态。
        self.battle_started_at = 0.0
        self.surrender_stage = ""
        if not self.daily_done:
            self.daily_stage = ""

        # 回到房间时若还有未完成的面板阶段，说明没有进入战斗，重置后重试。
        if self.panel_phase or self.run_pending:
            self.panel_phase = ""
            self.run_pending = False

        start = self._find_start(items)
        if start is None:
            time.sleep(0.6)
            return
        if time.time() - self.room_start_clicked_at < 3.0:
            time.sleep(0.4)
            return
        self.room_start_clicked_at = time.time()
        self.panel_phase = ""
        self._log("INFO", f"房间开始（第 {self.battles_started + 1}/{self.runs} 局）")
        self._click(context, start.box, wait=1.0)

    def _handle_selection(self, context: Any, items: list[TextItem]) -> bool:
        cards = POINT_CARDS.get(self.point_slot)
        if cards is None:
            self._once("unsupported_point", "WARN", f"未知的亲率分配：{self.point_slot}")
            time.sleep(0.6)
            return True

        # 第一步：点「亲率武将」按钮打开面板（旧版 一号位打开亲率 等节点）。
        if not self.panel_phase:
            self.panel_phase = "panel"
            self.panel_phase_at = time.time()
            self._log("INFO", "打开亲率武将面板")
            self._click(context, QINSHUAI_BUTTON, wait=0.9)
            return True

        # 第二步：面板打开后核认「确认」，按旧版分配三个位置的亲率武将。
        if self.panel_phase == "panel":
            if self._find_exact(items, "确认") is not None:
                self.panel_phase = "assigned"
                self.panel_phase_at = time.time()
                for card in cards:
                    self._click(context, PANEL_CARDS[card], wait=0.8)
                    recommend = RECOMMEND_BUTTONS.get(card)
                    if recommend is not None:
                        # 等卡片选中状态稳定后再点“推荐给他”，避免把上一张卡送错座位。
                        self._click(context, recommend, wait=0.8)
                self._log("INFO", f"亲率分配：{'、'.join(cards)}")
                time.sleep(0.4)
                return True
            if time.time() - self.panel_phase_at > 3.0:
                self.panel_phase = ""
                self._once("qinshuai_open_retry", "WARN", "没有等到亲率面板，重试打开")
            time.sleep(0.4)
            return True

        # 第三步：点「确认」，然后等待进入战斗（旧版 选中X号位武将成功点确定）。
        if self.panel_phase == "assigned":
            confirm = self._find_exact(items, "确认")
            if confirm is not None:
                self.panel_phase = "confirming"
                self.panel_phase_at = time.time()
                self.run_pending = True
                self._log("INFO", "确认亲率分配")
                self._click(context, confirm.box, wait=1.0)
                return True
            if time.time() - self.panel_phase_at > 3.0:
                self.panel_phase = ""
                self._once("qinshuai_panel_retry", "WARN", "面板确认按钮消失，重试")
            time.sleep(0.4)
            return True

        # 第四步：已确认，等待战斗画面。实测对局加载可能超过 20 秒，
        # 不要因等待时间短而重新点面板；run_pending 保留到真正进入战斗。
        if time.time() - self.panel_phase_at > 60.0:
            self.panel_phase = ""
            self._once("qinshuai_confirm_retry", "WARN", "确认亲率后没有进入战斗，重新打开面板")
        time.sleep(0.5)
        return True

    def _handle_battle_timeout(self, context: Any, items: list[TextItem]) -> bool:
        if self.surrender_timeout <= 0 or not self.battle_started_at:
            return False
        if time.time() - self.battle_started_at < self.surrender_timeout:
            return False
        menu_open = any(
            self._find_exact(items, label) is not None
            for label in ("装束", "好友", "收藏", "任务", "设置")
        )

        if self.surrender_stage == "":
            self.surrender_stage_at = time.time()
            if menu_open:
                self.surrender_stage = "clicked"
                self._log("WARN", f"战斗超过 {self.surrender_timeout} 秒，点击投降")
                self._click(context, SURRENDER_BUTTON, wait=1.0)
            else:
                self.surrender_stage = "opening"
                self._log("WARN", f"战斗超过 {self.surrender_timeout} 秒，打开菜单准备投降")
                self._click(context, BATTLE_MENU_BOX, wait=0.8)
            return True

        if self.surrender_stage == "opening":
            if menu_open:
                self.surrender_stage = "clicked"
                self.surrender_stage_at = time.time()
                self._log("INFO", "点击投降")
                self._click(context, SURRENDER_BUTTON, wait=1.0)
            elif time.time() - self.surrender_stage_at > 3.0:
                self.surrender_stage = ""
            else:
                time.sleep(0.5)
            return True

        if self.surrender_stage == "clicked":
            confirm = self._find_exact(items, "确认") or self._find_contains(items, "确认")
            if confirm is not None:
                self.surrender_stage = "confirming"
                self.surrender_stage_at = time.time()
                self._log("INFO", "确认投降")
                self._click(context, confirm.box, wait=1.0)
            elif time.time() - self.surrender_stage_at > 5.0:
                self.surrender_stage = ""
            else:
                time.sleep(0.5)
            return True

        time.sleep(0.6)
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
            # 描述文字被 OCR 截断时的兜底：任务标题是四字成语，尾字就是筛选依据。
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
                self._click(context, confirm.box, wait=1.2)
                return True
            time.sleep(0.4)
            return True
        if not self._daily_panel(items):
            return False

        claim = self._find_exact(items, "领取奖励")
        if claim is not None:
            self._log("INFO", "领取日常任务奖励")
            self._click(context, claim.box, wait=1.3)
            return True

        button = self._daily_refresh_button(items)
        if button is not None and self.daily_refresh_count < 12:
            self.daily_refresh_count += 1
            self.daily_stage = "confirm"
            self.daily_stage_at = time.time()
            self._log("INFO", f"刷新日常任务（第 {self.daily_refresh_count} 次）")
            self._click(context, button.box, wait=1.0)
            return True

        self._log("INFO", "退出日常任务面板")
        self._click(context, DAILY_BACK_BUTTON, wait=1.0)
        self.daily_done = True
        self.daily_stage = ""
        return True

    def step(self, context: Any, image: Any) -> None:
        if self.done:
            return
        items = ocr_items(context, image)
        if not items:
            time.sleep(0.5)
            return
        texts = [item.text for item in items]
        has = lambda key: any(key in text for text in texts)  # noqa: E731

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

        if self.red_packet_enabled and self.red_packet_active:
            if self._handle_red_packet_dialog(context, image, items):
                return

        is_selection = has("请选择本局要使用的武将") or (has("武将选择") and has("推荐给他"))
        is_room = (
            not is_selection
            and has("亲率武将")
            and (has("灵智") or has("邀请好友") or has("换房"))
        )
        is_battle = (
            has("初始手牌")
            or has("取消托管")
            or has("离开中")
            or (has("距离") and has("整理"))
            or bool(re.search(r"第\s*\d+\s*轮", " ".join(texts)))
        )

        if is_battle:
            if self.run_pending and not self.in_battle:
                self.run_pending = False
                self.in_battle = True
                self.battles_started += 1
                self.red_packet_active = False
                self.red_packet_battle_done = False
                self.red_packet_attempts = 0
                self.red_packet_claim_at = 0.0
                self.red_packet_jumps = 0
                self._log("INFO", f"第 {self.battles_started}/{self.runs} 局进入战斗")
            if not self.battle_started_at:
                self.battle_started_at = time.time()
            if (
                self.red_packet_enabled
                and not self.red_packet_battle_done
                and not self.red_packet_active
                and self.red_packet_attempts < 3
            ):
                boxes = template_boxes(
                    context,
                    image,
                    "red_packet.png",
                    roi=RED_PACKET_ICON_ROI,
                    threshold=0.5,
                )
                if boxes:
                    box, _score = boxes[0]
                    self.red_packet_attempts += 1
                    self.red_packet_active = True
                    self.red_packet_clicked_at = time.time()
                    self._log("INFO", "发现红包，点击打开")
                    self._click(context, [box[0] + box[2] // 2, box[1] + box[3] // 2, 1, 1], wait=0.8)
                    return
            if self._handle_battle_timeout(context, items):
                return
            if self.daily_enabled and not self.daily_done and not self.daily_stage:
                menu_open = any(
                    self._find_exact(items, label) is not None
                    for label in ("装束", "好友", "收藏", "任务", "设置")
                )
                if menu_open:
                    self.daily_stage = "opening"
                    self.daily_stage_at = time.time()
                    self._log("INFO", "打开日常任务面板")
                    self._click(context, DAILY_TASK_ICON, wait=1.0)
                    return
            # 战斗、战前换牌、结算、托管全部交给通用战斗规则。
            super().step(context, image)
            return

        if is_selection:
            self._handle_selection(context, items)
            return

        if is_room:
            self._start_room_battle(context, items)
            return

        # 其他画面按通用规则处理（结算、确认、点击空白等）。
        super().step(context, image)


class GongxingStepAction(CustomAction):
    def __init__(self, session: "Session"):
        super().__init__()
        self.session = session

    def run(self, context, argv: CustomAction.RunArg) -> bool:
        try:
            engine = self.session.run_data.get(ENGINE_KEY)
            if not isinstance(engine, GongxingStepEngine):
                engine = GongxingStepEngine(self.session)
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
            self.session.log("ERROR", f"[Gongxing] 步骤异常：{exc}")
            time.sleep(0.8)
        return True
