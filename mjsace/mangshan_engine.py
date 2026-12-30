"""邙山破阵的屏幕推进引擎。

流程：战役页/模式入口 -> 创建房间 -> 选择难度 -> 灵智人机 -> 宠物 ->
亲率选将（中间给队友、左边给自己）-> 战斗/托管/驰援选择 -> 回房间自动下一局。
公共战斗、弹窗和结算规则复用 OdysseyStepEngine。
"""

from __future__ import annotations

import time
from typing import Any, TYPE_CHECKING

from maa.custom_action import CustomAction

from .odyssey_engine import ENGINE_KEY, OdysseyStepEngine
from .vision import TextItem, ocr_items

if TYPE_CHECKING:
    from .session import Session

# 创建房间对话框左侧难度按钮（1280x720）。
MANGSHAN_DIFFICULTY_POINTS = {
    "普通": [232, 233],
    "挑战": [232, 320],
    "极限": [232, 417],
}
MANGSHAN_CREATE_ENTRY_POINT = [995, 628]
MANGSHAN_CREATE_BUTTON_POINT = [828, 553]
MANGSHAN_CAMPAIGN_CARD_POINT = [1000, 370]
MANGSHAN_LINGZHI_POINT = [1147, 150]
MANGSHAN_AI_PET_PLUS_POINT = [972, 487]
MANGSHAN_PET_OUTSIDE_POINT = [620, 250]
MANGSHAN_START_POINT = [1165, 620]

# 亲率面板：中间牌推荐给队友，左边牌给自己，最后确认。
MANGSHAN_QINSHUAI_POINT = [1218, 452]
MANGSHAN_PANEL_MIDDLE_POINT = [900, 260]
MANGSHAN_RECOMMEND_POINT = [335, 397]
MANGSHAN_PANEL_LEFT_POINT = [760, 260]
MANGSHAN_PANEL_CONFIRM_POINT = [940, 422]


def _point_box(point: list[int] | tuple[int, int], size: int = 12) -> list[int]:
    x, y = point
    return [int(x) - size // 2, int(y) - size // 2, size, size]


class MangshanStepEngine(OdysseyStepEngine):
    def __init__(self, session: "Session"):
        super().__init__(session)
        self._engine_kind = "mangshan"
        self.auto_loop = bool(self.values.get("auto_loop", True))
        difficulty = str(self.values.get("difficulty") or "挑战").strip()
        self.difficulty = difficulty if difficulty in MANGSHAN_DIFFICULTY_POINTS else "挑战"
        self.ai_pet = str(self.values.get("ai_pet") or "乌角鲨").strip()
        self.battle_choice = str(self.values.get("battle_choice") or "驰突金墉").strip()
        if self.battle_choice not in ("驰突金墉", "决胜邙山"):
            self.battle_choice = "驰突金墉"
        self.difficulty_chosen = False
        self.ai_clicked_at = 0.0
        self.pet_requested_at = 0.0
        self.start_clicked_at = 0.0
        self.pet_done = False
        self.selection_done = False
        self.battle_started = False
        self.create_clicked_at = 0.0
        self.pet_missing_logged = False

    def _log(self, level: str, text: str) -> None:
        self.session.log(level, f"[Mangshan] {text}")

    @staticmethod
    def _is_campaign(items: list[TextItem]) -> bool:
        return any("邙山破阵" in item.text for item in items) and any(
            "战役" in item.text for item in items
        )

    @staticmethod
    def _is_mode_entry(items: list[TextItem]) -> bool:
        texts = " ".join(item.text for item in items)
        return "创建房间" in texts and ("快速加入" in texts or "查找房间" in texts)

    @staticmethod
    def _is_create_dialog(items: list[TextItem]) -> bool:
        texts = " ".join(item.text for item in items)
        return "房间名称" in texts or "进入等级" in texts

    @staticmethod
    def _is_selection(items: list[TextItem]) -> bool:
        texts = " ".join(item.text for item in items)
        return "武将选择" in texts or "请选择本局要使用的武将" in texts

    @staticmethod
    def _is_room(items: list[TextItem]) -> bool:
        texts = " ".join(item.text for item in items)
        if "武将选择" in texts:
            return False
        return "邀请好友" in texts or "已准备" in texts

    def _reset_new_room(self) -> None:
        self.difficulty_chosen = False
        self.ai_clicked_at = 0.0
        self.pet_requested_at = 0.0
        self.start_clicked_at = 0.0
        self.pet_done = False
        self.selection_done = False
        self.battle_started = False
        self.create_clicked_at = 0.0
        self.pet_missing_logged = False

    def _handle_after_battle(self) -> bool:
        """房间/入口重新出现时处理循环或结束。"""
        if not self.battle_started:
            return False
        if not self.auto_loop:
            self._finish("已完成 1 局")
            return True
        self.selection_done = False
        self.battle_started = False
        self.start_clicked_at = 0.0
        return False

    def _click_point(self, context: Any, point: list[int] | tuple[int, int], wait: float) -> None:
        self._click(context, _point_box(point), wait=wait)

    def _handle_mode_entry(self, context: Any) -> None:
        finished = self._handle_after_battle()
        if finished:
            return
        self._reset_new_room()
        self._log("INFO", "进入邙山破阵，创建房间")
        self._click_point(context, MANGSHAN_CREATE_ENTRY_POINT, wait=0.8)

    def _handle_create_dialog(self, context: Any, items: list[TextItem], image: Any) -> None:
        if not self.difficulty_chosen:
            # 优先用 OCR 找难度文字；找不到时退回固定点。
            label = next(
                (item for item in items if self.difficulty in item.text),
                None,
            )
            if label is not None:
                self._click(context, label.box, wait=0.45)
            else:
                self._click_point(
                    context, MANGSHAN_DIFFICULTY_POINTS[self.difficulty], wait=0.45
                )
            self.difficulty_chosen = True
            self._log("INFO", f"选择房间难度：{self.difficulty}")
            return
        if time.time() - self.create_clicked_at < 1.2:
            time.sleep(0.25)
            return
        self.create_clicked_at = time.time()
        self._log("INFO", "点击创建房间")
        self._click_point(context, MANGSHAN_CREATE_BUTTON_POINT, wait=0.9)

    def _handle_pet_picker(self, context: Any, items: list[TextItem]) -> None:
        target_name = self.ai_pet or "乌角鲨"
        candidates = [
            item
            for item in items
            if target_name and target_name in item.text and item.box[1] > 350
        ]
        if not candidates:
            if not self.pet_missing_logged:
                self.pet_missing_logged = True
                self._log("ERROR", f"未在伙伴列表中找到宠物：{target_name}")
            time.sleep(0.5)
            return
        target = max(candidates, key=lambda item: item.box[1])
        x = int(target.box[0] + target.box[2] / 2)
        y = int(target.box[1] - 38)
        self._log("INFO", f"选择人机宠物：{target_name}")
        self._click(context, [x - 10, y - 10, 20, 20], wait=0.35)
        self._click_point(context, MANGSHAN_PET_OUTSIDE_POINT, wait=0.55)
        self.pet_done = True
        self.pet_requested_at = 0.0

    def _handle_room(self, context: Any, items: list[TextItem]) -> None:
        if self._handle_after_battle():
            return

        invite = any("邀请好友" in item.text for item in items)
        if invite:
            now = time.time()
            if now - self.ai_clicked_at >= 1.5:
                self.ai_clicked_at = now
                self._log("INFO", "点击灵智添加人机队友")
                self._click_point(context, MANGSHAN_LINGZHI_POINT, wait=0.9)
            else:
                time.sleep(0.3)
            return

        # 只要邀请好友已消失，就说明人机位已存在。
        if not self.pet_done:
            if not self.pet_requested_at or time.time() - self.pet_requested_at >= 2.0:
                self.pet_requested_at = time.time()
                self._log("INFO", "打开人机队友宠物选择")
                self._click_point(context, MANGSHAN_AI_PET_PLUS_POINT, wait=0.7)
            else:
                time.sleep(0.3)
            return

        if "已准备" not in " ".join(item.text for item in items):
            time.sleep(0.35)
            return
        start = next((item for item in items if item.text.strip() == "开始"), None)
        if start is None:
            time.sleep(0.35)
            return
        if time.time() - self.start_clicked_at < 1.5:
            time.sleep(0.3)
            return
        self.start_clicked_at = time.time()
        self.selection_done = False
        self._log("INFO", "点击开始")
        self._click(context, start.box, wait=0.9)

    def _handle_selection(self, context: Any) -> None:
        if self.selection_done:
            time.sleep(0.35)
            return
        self._log("INFO", "亲率选将：中间给队友，左边给自己")
        self._click_point(context, MANGSHAN_QINSHUAI_POINT, wait=0.75)
        self._click_point(context, MANGSHAN_PANEL_MIDDLE_POINT, wait=0.15)
        self._click_point(context, MANGSHAN_RECOMMEND_POINT, wait=0.25)
        self._click_point(context, MANGSHAN_PANEL_LEFT_POINT, wait=0.15)
        self._click_point(context, MANGSHAN_PANEL_CONFIRM_POINT, wait=0.75)
        self.selection_done = True
        self.battle_started = True

    def _handle_battle_choice(self, context: Any, items: list[TextItem]) -> bool:
        if not any("是否驰援金墉城" in item.text for item in items):
            return False
        target = next(
            (item for item in items if self.battle_choice in item.text),
            None,
        )
        if target is None:
            time.sleep(0.35)
            return True
        self._log("INFO", f"驰援选择：{self.battle_choice}")
        self._click(context, target.box, wait=0.8)
        return True

    def _handle_campaign(self, context: Any, items: list[TextItem]) -> bool:
        if not self._is_campaign(items):
            return False
        # 已经是模式入口时由 _is_mode_entry 处理。
        if self._is_mode_entry(items):
            return False
        card = next((item for item in items if "邙山破阵" in item.text), None)
        if card is None:
            return False
        self._log("INFO", "点击战役页邙山破阵")
        self._click(context, card.box, wait=1.0)
        return True

    def step(self, context: Any, image: Any) -> None:
        if self.done:
            return
        items = ocr_items(context, image)
        if not items:
            time.sleep(0.5)
            return
        texts = " ".join(item.text for item in items)

        if "选择伙伴" in texts:
            self._handle_pet_picker(context, items)
            return

        if self._is_selection(items):
            self._handle_selection(context)
            return

        if self._handle_battle_choice(context, items):
            return

        if self._is_create_dialog(items):
            self._handle_create_dialog(context, items, image)
            return

        if self._is_room(items):
            self._handle_room(context, items)
            return

        if self._is_mode_entry(items):
            self._handle_mode_entry(context)
            return

        if self._handle_campaign(context, items):
            return

        # 战斗、初始手牌、弹窗、结算和托管沿用公共规则。
        super().step(context, image)


class MangshanStepAction(CustomAction):
    def __init__(self, session: "Session"):
        super().__init__()
        self.session = session

    def run(self, context, argv: CustomAction.RunArg) -> bool:
        try:
            engine = self.session.run_data.get(ENGINE_KEY)
            if not isinstance(engine, MangshanStepEngine):
                engine = MangshanStepEngine(self.session)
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
            self.session.log("ERROR", f"[Mangshan] 步骤异常：{exc}")
        return True
