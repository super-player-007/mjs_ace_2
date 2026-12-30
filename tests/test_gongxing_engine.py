import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from mjsace.gongxing_engine import (
    BATTLE_MENU_BOX,
    DAILY_BACK_BUTTON,
    DAILY_TASK_ICON,
    GongxingStepEngine,
    PANEL_CARDS,
    QINSHUAI_BUTTON,
    RECOMMEND_BUTTONS,
    SURRENDER_BUTTON,
)
from mjsace.odyssey_engine import OdysseyStepEngine, _center
from mjsace.vision import TextItem


class FakeJob:
    done = True
    succeeded = True


class FakeController:
    def __init__(self):
        self.clicks: list[tuple[int, int]] = []
        self.keys: list[int] = []

    def post_click(self, x, y):
        self.clicks.append((x, y))
        return FakeJob()

    def post_press_key(self, key):
        self.keys.append(key)
        return FakeJob()


class FakeContext:
    def __init__(self):
        self.tasker = SimpleNamespace(controller=FakeController())


class FakeSession:
    def __init__(
        self,
        root: Path,
        point_slot: str = "全部",
        runs: int = 1,
        auto_loop: bool = False,
    ):
        self.root = root
        self.run_data = {
            "task_values": {
                "point_slot": point_slot,
                "runs": runs,
                "auto_loop": auto_loop,
            },
        }
        self.lines: list[tuple[str, str]] = []

    def log(self, level: str, text: str) -> None:
        self.lines.append((level, text))


def item(text: str, x: int = 0, y: int = 0, w: int = 100, h: int = 30) -> TextItem:
    return TextItem(text, [x, y, w, h])


SELECTION_ITEMS = [
    item("武将选择", 50, 30),
    item("请选择本局要使用的武将", 500, 430),
    item("亲率武将", 480, 395),
    item("推荐给他", 600, 430),
    item("推荐给他", 1000, 430),
]


class GongxingEngineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def engine(self, point_slot: str = "全部", runs: int = 1, auto_loop: bool = False):
        self.session = FakeSession(
            self.root, point_slot=point_slot, runs=runs, auto_loop=auto_loop
        )
        engine = GongxingStepEngine(self.session)
        engine._log = lambda level, text: self.session.log(level, text)  # type: ignore[method-assign]
        return engine

    def panel_items(self, confirm_box=(690, 360, 60, 30)):
        return [
            *SELECTION_ITEMS,
            item("确认", *confirm_box),
        ]

    @patch("mjsace.gongxing_engine.ocr_items")
    @patch("mjsace.odyssey_engine.time.sleep", return_value=None)
    def test_full_flow_assigns_bots_then_self_and_finishes(self, _sleep, ocr):
        engine = self.engine()
        context = FakeContext()
        ocr.return_value = SELECTION_ITEMS
        engine.step(context, object())
        self.assertEqual(
            context.tasker.controller.clicks,
            [_center(QINSHUAI_BUTTON)],
        )

        ocr.return_value = self.panel_items()
        engine.step(context, object())
        clicks = context.tasker.controller.clicks
        self.assertEqual(
            clicks[1:],
            [
                _center(PANEL_CARDS["middle"]),
                _center(RECOMMEND_BUTTONS["middle"]),
                _center(PANEL_CARDS["right"]),
                _center(RECOMMEND_BUTTONS["right"]),
                _center(PANEL_CARDS["left"]),
            ],
        )

        ocr.return_value = self.panel_items()
        engine.step(context, object())
        self.assertEqual(context.tasker.controller.clicks[-1], (720, 375))
        self.assertTrue(engine.run_pending)

        ocr.return_value = [item("初始手牌", 500, 300), item("第1轮", 50, 50)]
        with patch.object(OdysseyStepEngine, "step", return_value=None):
            engine.step(context, object())
        self.assertEqual(engine.battles_started, 1)
        self.assertTrue(engine.in_battle)
        self.assertFalse(engine.run_pending)

        ocr.return_value = [
            item("亲率武将", 480, 395),
            item("灵智", 900, 100),
            item("开始", 1000, 500),
        ]
        engine.step(context, object())
        self.assertTrue(engine.done)

    def test_slow_battle_load_keeps_waiting_without_reopening_panel(self):
        engine = self.engine()
        context = FakeContext()
        engine.panel_phase = "confirming"
        engine.panel_phase_at = time.time() - 30
        engine._handle_selection(context, self.panel_items())
        self.assertEqual(engine.panel_phase, "confirming")
        self.assertEqual(context.tasker.controller.clicks, [])

        engine.panel_phase_at = time.time() - 70
        engine._handle_selection(context, self.panel_items())
        self.assertEqual(engine.panel_phase, "")
        self.assertTrue(any("确认亲率后没有进入战斗" in line for _level, line in self.session.lines))

    @patch("mjsace.gongxing_engine.template_boxes", return_value=[])
    @patch("mjsace.gongxing_engine.ocr_items")
    @patch("mjsace.odyssey_engine.time.sleep", return_value=None)
    def test_red_packet_dialog_chat_claim_close(self, _sleep, ocr, _templates):
        engine = self.engine()
        context = FakeContext()
        engine.red_packet_active = True
        ocr.return_value = []
        engine._handle_red_packet_dialog(context, object(), [item("全部频道", 90, 300, 90, 30)])
        self.assertEqual(context.tasker.controller.clicks[-1], (135, 315))
        engine._handle_red_packet_dialog(
            context,
            object(),
            [item("综合", 90, 230), item("系统", 90, 270), item("模式", 90, 360), item("公会", 90, 320)],
        )
        self.assertEqual(context.tasker.controller.clicks[-1], (140, 335))
        engine._handle_red_packet_dialog(context, object(), [item("点击领取", 300, 300, 80, 30)])
        self.assertEqual(context.tasker.controller.clicks[-1], (340, 315))
        ocr.return_value = [item("红包")]
        self.assertTrue(engine._handle_red_packet_dialog(context, object(), []))
        self.assertEqual(context.tasker.controller.clicks[-1], (864, 117))
        self.assertEqual(engine.red_packets_claimed, 1)
        self.assertTrue(engine.red_packet_active)
        ocr.return_value = []
        engine._handle_red_packet_dialog(
            context,
            object(),
            [item("综合", 90, 230), item("系统", 90, 270), item("模式", 90, 360), item("点击跳转", 450, 140, 80, 30)],
        )
        self.assertEqual(context.tasker.controller.clicks[-1], (490, 155))
        self.assertEqual(engine.red_packet_jumps, 1)
        self.assertTrue(engine.red_packet_active)
        engine.red_packet_jumps = 3
        engine._handle_red_packet_dialog(context, object(), [item("点击跳转", 450, 140, 80, 30)])
        self.assertEqual(context.tasker.controller.clicks[-1], (960, 240))
        self.assertFalse(engine.red_packet_active)
        self.assertTrue(engine.red_packet_battle_done)

    @patch("mjsace.gongxing_engine.template_boxes")
    @patch("mjsace.gongxing_engine.ocr_items")
    @patch("mjsace.odyssey_engine.time.sleep", return_value=None)
    def test_red_packet_icon_is_clicked_in_battle(self, _sleep, ocr, templates):
        engine = self.engine()
        context = FakeContext()
        ocr.return_value = [item("初始手牌", 500, 300), item("第1轮", 50, 50)]
        templates.return_value = [([50, 450, 54, 41], 0.93)]
        engine.run_pending = True
        engine.step(context, object())
        self.assertTrue(engine.in_battle)
        self.assertTrue(engine.red_packet_active)
        self.assertEqual(context.tasker.controller.clicks[-1], (77, 470))
        self.assertEqual(engine.battles_started, 1)

    @patch("mjsace.gongxing_engine.ocr_items")
    @patch("mjsace.odyssey_engine.time.sleep", return_value=None)
    def test_single_seat_only_clicks_requested_card(self, _sleep, ocr):
        engine = self.engine(point_slot="2号位")
        context = FakeContext()
        ocr.return_value = SELECTION_ITEMS
        engine.step(context, object())
        ocr.return_value = self.panel_items()
        engine.step(context, object())
        self.assertEqual(
            context.tasker.controller.clicks[1:],
            [
                _center(PANEL_CARDS["middle"]),
                _center(RECOMMEND_BUTTONS["middle"]),
            ],
        )

    @patch("mjsace.gongxing_engine.ocr_items")
    @patch("mjsace.odyssey_engine.time.sleep", return_value=None)
    def test_room_continues_until_run_count(self, _sleep, ocr):
        engine = self.engine(runs=2)
        engine.in_battle = True
        engine.battles_started = 1
        engine.run_pending = True
        context = FakeContext()
        ocr.return_value = [
            item("亲率武将", 480, 395),
            item("灵智", 900, 100),
            item("开始", 1000, 500),
        ]
        engine.step(context, object())
        self.assertFalse(engine.done)
        self.assertFalse(engine.in_battle)
        self.assertEqual(context.tasker.controller.clicks[-1], (1050, 515))

    @patch("mjsace.gongxing_engine.ocr_items")
    @patch("mjsace.odyssey_engine.time.sleep", return_value=None)
    def test_auto_loop_restarts_after_run_count(self, _sleep, ocr):
        engine = self.engine(runs=1, auto_loop=True)
        engine.in_battle = True
        engine.battles_started = 1
        engine.run_pending = True
        context = FakeContext()
        ocr.return_value = [
            item("亲率武将", 480, 395),
            item("灵智", 900, 100),
            item("开始", 1000, 500),
        ]
        engine.step(context, object())
        self.assertFalse(engine.done)
        self.assertFalse(engine.in_battle)
        self.assertEqual(engine.battles_started, 0)
        self.assertEqual(context.tasker.controller.clicks[-1], (1050, 515))
        self.assertTrue(any("自动开始下一轮" in text for _level, text in self.session.lines))

    def test_old_no_point_value_maps_to_all(self):
        engine = self.engine(point_slot="不点将")
        self.assertEqual(engine.point_slot, "全部")

    @patch("mjsace.gongxing_engine.ocr_items")
    @patch("mjsace.odyssey_engine.time.sleep", return_value=None)
    def test_daily_tasks_claim_refresh_and_exit(self, _sleep, ocr):
        engine = self.engine()
        engine.daily_enabled = True
        engine.daily_done = False
        engine.daily_skips = ["打出2张易"]
        engine.daily_tails = {"变"}
        context = FakeContext()

        ocr.return_value = [
            item("第1轮", 50, 50),
            item("装束", 700, 80),
            item("任务", 900, 80),
            item("设置", 1000, 80),
        ]
        engine.step(context, object())
        self.assertEqual(context.tasker.controller.clicks[-1], _center(DAILY_TASK_ICON))
        self.assertEqual(engine.daily_stage, "opening")

        panel = [item("任务", 50, 40), item("成就", 60, 150), item("每日04:00更新", 700, 650)]
        ocr.return_value = [*panel, item("领取奖励", 400, 400, 100, 30)]
        engine.step(context, object())
        self.assertEqual(context.tasker.controller.clicks[-1], (450, 415))
        self.assertEqual(engine.daily_stage, "panel")

        ocr.return_value = [
            *panel,
            item("打出2张易", 400, 300, 120, 30),
            item("刷新", 400, 400, 80, 30),
        ]
        engine.step(context, object())
        self.assertEqual(context.tasker.controller.clicks[-1], (440, 415))
        self.assertEqual(engine.daily_stage, "confirm")
        self.assertEqual(engine.daily_refresh_count, 1)

        ocr.return_value = [
            item("刷新任务", 500, 200),
            item("是否消耗军令状", 400, 300),
            item("今日登录不再提示", 450, 400),
            item("确定", 400, 450, 80, 30),
            item("取消", 600, 450, 80, 30),
        ]
        engine.step(context, object())
        self.assertEqual(context.tasker.controller.clicks[-1], (440, 465))
        self.assertEqual(engine.daily_stage, "panel")

        ocr.return_value = panel
        engine.step(context, object())
        self.assertEqual(context.tasker.controller.clicks[-1], _center(DAILY_BACK_BUTTON))
        self.assertTrue(engine.daily_done)

    @patch("mjsace.gongxing_engine.ocr_items")
    @patch("mjsace.odyssey_engine.time.sleep", return_value=None)
    def test_battle_timeout_opens_menu_surrenders_and_confirms(self, _sleep, ocr):
        engine = self.engine()
        engine.surrender_timeout = 5
        engine.battle_started_at = time.time() - 10
        context = FakeContext()
        ocr.return_value = [item("初始手牌", 500, 300), item("第1轮", 50, 50)]
        engine.step(context, object())
        self.assertEqual(context.tasker.controller.clicks[-1], _center(BATTLE_MENU_BOX))
        self.assertEqual(engine.surrender_stage, "opening")

        ocr.return_value = [
            item("第1轮", 50, 50),
            item("第0轮", 50, 50),
            item("装束", 700, 80),
            item("设置", 900, 80),
        ]
        engine.step(context, object())
        self.assertEqual(context.tasker.controller.clicks[-1], _center(SURRENDER_BUTTON))
        self.assertEqual(engine.surrender_stage, "clicked")

        ocr.return_value = [
            item("第1轮", 50, 50),
            item("确认", 600, 420, 80, 30),
            item("取消", 760, 420, 80, 30),
        ]
        engine.step(context, object())
        self.assertEqual(context.tasker.controller.clicks[-1], (640, 435))
        self.assertEqual(engine.surrender_stage, "confirming")
