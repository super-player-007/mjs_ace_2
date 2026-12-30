"""公会战跟车的屏幕推进引擎。

按旧版「公会战跟车.json」的行为参考实现：从公会战房间准备页开始，
点准备、处理选将/亲率、战斗托管与攻守胜负结算，然后回到房间继续等待。
当前只做了代码接入，需在公会战开放时做实机验收。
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

# 旧版「公会战跟车.json」中的 1280x720 坐标。
DEFAULT_SELECT_TARGETS = (
    [146, 313, 49, 58],
    [546, 313, 52, 66],
    [939, 314, 49, 67],
)
POINT2_OPEN = [796, 392, 31, 23]
POINT2_SELECT = [342, 188, 63, 103]
POINT3_OPEN = [1187, 392, 31, 24]
POINT3_SELECT = [731, 187, 63, 95]
BATTLE_RESULT_TARGET = [593, 621, 93, 37]


class GuildFollowStepEngine(OdysseyStepEngine):
    def __init__(self, session: "Session"):
        super().__init__(session)
        self._engine_kind = "guild_follow"
        self.point2 = bool(self.values.get("point2"))
        self.point3 = bool(self.values.get("point3"))
        self.selection_phase = ""
        self.selection_phase_at = 0.0

    def _log(self, level: str, text: str) -> None:
        self.session.log(level, f"[GuildFollow] {text}")

    def _selection_screen(self, items: list[TextItem]) -> bool:
        return (
            self._has(items, "请选择本局要使用的武将")
            or self._has(items, "武将选择")
            or (bool(self.selection_phase) and self._find_exact(items, "确定") is not None)
        )

    def _handle_selection(self, context: Any, items: list[TextItem]) -> bool:
        if self.selection_phase == "done":
            time.sleep(0.4)
            return True

        if not self.selection_phase:
            if self.point2:
                self.selection_phase = "point2_open"
                self.selection_phase_at = time.time()
                self._log("INFO", "二号位点将：点击二号位亲率")
                self._click(context, POINT2_OPEN, wait=0.9)
                return True
            if self.point3:
                self.selection_phase = "point3_open"
                self.selection_phase_at = time.time()
                self._log("INFO", "三号位点将：点击三号位亲率")
                self._click(context, POINT3_OPEN, wait=0.9)
                return True
            self.selection_phase = "default"
            self.selection_phase_at = time.time()
            for target in DEFAULT_SELECT_TARGETS:
                self._click(context, target, wait=0.45)
            confirm = self._find_exact(items, "确定")
            if confirm is not None:
                self._click(context, confirm.box, wait=0.9)
                self.selection_phase = "done"
            else:
                self.selection_phase = "default_confirm"
            self._log("INFO", "默认选将：三个位置左下角武将并确认")
            return True

        if self.selection_phase == "default_confirm":
            confirm = self._find_exact(items, "确定")
            if confirm is not None:
                self.selection_phase = "done"
                self.selection_phase_at = time.time()
                self._click(context, confirm.box, wait=0.9)
            elif time.time() - self.selection_phase_at > 3.0:
                self.selection_phase = ""
            else:
                time.sleep(0.4)
            return True

        if self.selection_phase == "point2_open":
            if self._has(items, "确认"):
                self.selection_phase = "point2_select"
                self.selection_phase_at = time.time()
                self._log("INFO", "二号位点将：选择左列武将")
                self._click(context, POINT2_SELECT, wait=0.9)
                return True
            time.sleep(0.4)
            return True
        if self.selection_phase == "point2_select":
            confirm = self._find_exact(items, "确定") or self._find_exact(items, "确认")
            if confirm is not None:
                self.selection_phase = "point2_confirm"
                self.selection_phase_at = time.time()
                self._log("INFO", "二号位点将：确认")
                self._click(context, confirm.box, wait=0.9)
                return True
            time.sleep(0.4)
            return True
        if self.selection_phase == "point2_confirm":
            if self.point3:
                self.selection_phase = "point3_open"
                self.selection_phase_at = time.time()
                self._click(context, POINT3_OPEN, wait=0.9)
            else:
                self.selection_phase = "done"
            return True

        if self.selection_phase == "point3_open":
            if self._has(items, "确认"):
                self.selection_phase = "point3_select"
                self.selection_phase_at = time.time()
                self._log("INFO", "三号位点将：选择左列武将")
                self._click(context, POINT3_SELECT, wait=0.9)
                return True
            time.sleep(0.4)
            return True
        if self.selection_phase == "point3_select":
            confirm = self._find_exact(items, "确定") or self._find_exact(items, "确认")
            if confirm is not None:
                self.selection_phase = "point3_confirm"
                self.selection_phase_at = time.time()
                self._log("INFO", "三号位点将：确认")
                self._click(context, confirm.box, wait=0.9)
                return True
            time.sleep(0.4)
            return True
        if self.selection_phase == "point3_confirm":
            self.selection_phase = "done"
            return True
        return True

    def _guild_result(self, context: Any, items: list[TextItem]) -> bool:
        if self._has(items, "赤玉分配"):
            self._log("INFO", "取消分配赤玉")
            self._click(context, [1058, 137, 1, 1], wait=0.9)
            return True
        if self._has(items, "攻方胜利") or self._has(items, "守方胜利"):
            self._log("INFO", "处理公会战攻守胜负")
            self._click(context, BATTLE_RESULT_TARGET, wait=1.0)
            return True
        if self._has(items, "赤玉") and (
            self._find_exact(items, "确定") is not None or self._find_exact(items, "确认") is not None
        ):
            confirm = self._find_exact(items, "确定") or self._find_exact(items, "确认")
            self._log("INFO", "确认赤玉结算")
            self._click(context, confirm.box, wait=1.0)
            return True
        if self._has(items, "奖励") and (
            self._find_exact(items, "确定") is not None or self._find_exact(items, "确认") is not None
        ):
            confirm = self._find_exact(items, "确定") or self._find_exact(items, "确认")
            self._log("INFO", "确认公会战奖励")
            self._click(context, confirm.box, wait=1.0)
            return True
        blank = self._find_exact(items, "空白") or self._find_contains(items, "空白")
        if blank is not None:
            self._log("INFO", "关闭公会战空白提示")
            self._click(context, blank.box, wait=1.0)
            return True
        return False

    def step(self, context: Any, image: Any) -> None:
        if self.done:
            return
        items = ocr_items(context, image)
        if not items:
            time.sleep(0.5)
            return
        texts = [item.text for item in items]
        has = lambda key: any(key in text for text in texts)  # noqa: E731

        is_battle = (
            has("初始手牌")
            or has("取消托管")
            or has("离开中")
            or (has("距离") and has("整理"))
            or bool(re.search(r"第\s*\d+\s*轮", " ".join(texts)))
        )

        if self._selection_screen(items) and not is_battle:
            self._handle_selection(context, items)
            return

        if self._guild_result(context, items):
            return

        if not is_battle and not has("准备") and (has("创建房间") or has("查找房间")):
            self._finish("公会战房间已结束或回到大厅")
            return

        ready = self._find_exact(items, "准备")
        if ready is not None and not is_battle:
            if self.selection_phase:
                self.selection_phase = ""
            self._log("INFO", "点击公会战准备")
            self._click(context, ready.box, wait=1.0)
            return

        # 战斗、结算、托管以及通用的点击空白/下一步由通用规则接管。
        super().step(context, image)


class GuildFollowStepAction(CustomAction):
    def __init__(self, session: "Session"):
        super().__init__()
        self.session = session

    def run(self, context, argv: CustomAction.RunArg) -> bool:
        try:
            engine = self.session.run_data.get(ENGINE_KEY)
            if not isinstance(engine, GuildFollowStepEngine):
                engine = GuildFollowStepEngine(self.session)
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
            self.session.log("ERROR", f"[GuildFollow] 步骤异常：{exc}")
            time.sleep(0.8)
        return True
