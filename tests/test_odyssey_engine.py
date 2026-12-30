from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from mjsace.odyssey_engine import (
    DAILY_BACK_BUTTON,
    DAILY_TASK_ICON,
    GENERAL_LIST_ROI,
    GIFT_TITLE_ROI,
    ODYSSEY_GAME_BATTLE_ROI,
    ODYSSEY_GAME_LOGIN_ROI,
    ODYSSEY_GAME_ODYSSEY_ROI,
    ODYSSEY_HUODUI_OPTIONS,
    ODYSSEY_MAP_SPECIAL_NODES,
    ODYSSEY_EXIT_SELECTION_BOX,
    ODYSSEY_START_CARD_BOX,
    REWARD_PANEL_ROI,
    SCREEN,
    OdysseyStepEngine,
    _center,
    _core,
)
from mjsace.vision import TextItem


class FakeJob:
    done = True
    succeeded = True


class FakeController:
    def __init__(self):
        self.clicks: list[tuple[int, int]] = []
        self.inputs: list[str] = []

    def post_click(self, x, y):
        self.clicks.append((x, y))
        return FakeJob()

    def post_input_text(self, text):
        self.inputs.append(text)
        return FakeJob()


class FakeContext:
    def __init__(self):
        self.tasker = SimpleNamespace(controller=FakeController())


def text_item(text: str, x: int = 0, y: int = 0, w: int = 100, h: int = 30) -> TextItem:
    return TextItem(text, [x, y, w, h])


class FakeSession:
    def __init__(self, root: Path):
        self.root = root
        self.run_data = {
            "task_values": {
                "cat1_list": "吕布,张角",
                "cat2_list": "龙且,鲁肃",
                "cat3_list": "步练师,郭嘉",
                "cat4_list": "武猛",
                "cat5_list": "陈胜",
                "cat6_list": "公瑾",
                "fallback_priority": "资助,驰援,并肩作战,武将牌",
                "max_levels": 200,
            }
        }
        self.lines: list[tuple[str, str]] = []

    def log(self, level: str, text: str) -> None:
        self.lines.append((level, text))


class OdysseyEngineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.session = FakeSession(Path(self.temp.name))
        self.engine = OdysseyStepEngine(self.session)

    def tearDown(self):
        self.temp.cleanup()

    def test_core_strips_suffix(self):
        self.assertEqual(_core("步练师赠礼"), "步练师")
        self.assertEqual(_core("郭嘉"), "郭嘉")

    def test_gift_category_priority(self):
        self.assertEqual(self.engine._category_for("张角赠礼"), "cat1")
        self.assertEqual(self.engine._category_for("步练师赠礼"), "cat3")
        self.engine.gift_claimed["cat1"].add("吕布")
        self.assertIsNone(self.engine._category_for("吕布赠礼"))
        self.assertEqual(self.engine._category_for("郭嘉赠礼"), "cat3")

    def test_reward_plans(self):
        self.assertEqual(self.engine._reward_plan("cat1")[:2], ["信物", "资助"])
        self.assertEqual(self.engine._reward_plan("cat2")[:2], ["驰援", "资助"])
        self.assertEqual(self.engine._reward_plan("cat3")[:3], ["资助", "驰援", "并肩作战"])
        self.assertEqual(self.engine._reward_plan("fallback")[:2], ["资助", "驰援"])

    def test_ban_only_applies_to_fallback(self):
        self.assertEqual(self.engine._banned_for("公瑾赠礼", "fallback"), {"资助"})
        self.assertEqual(self.engine._banned_for("公瑾赠礼", "cat3"), set())
        self.assertEqual(self.engine._banned_for("张角赠礼", "fallback"), set())

    def test_floor_parser(self):
        items = [TextItem("当前挑战：94层", [0, 0, 10, 10])]
        self.assertEqual(self.engine._floor(items), 94)
        self.assertIsNone(self.engine._floor([TextItem("千里单骑", [0, 0, 10, 10])]))

    def test_pair_file_round_trip(self):
        self.engine._record_pair("陆逊", "伯言")
        self.assertEqual(self.engine._pairs().get("陆逊"), "伯言")

    def test_purchase_button_uses_lower_button(self):
        items = [
            TextItem("购买", [500, 100, 60, 30]),
            TextItem("20购买", [400, 470, 140, 40]),
        ]
        button = self.engine._find_purchase_button(items)
        self.assertIsNotNone(button)
        self.assertEqual(button.text, "20购买")

    def test_home_continue_clicks_resume(self):
        items = [
            text_item("千里单骑", 100, 100),
            text_item("继续挑战", 1100, 600, 100, 40),
            text_item("难度选择", 900, 600),
        ]
        context = FakeContext()
        with patch("mjsace.odyssey_engine.ocr_items", return_value=items), patch(
            "mjsace.odyssey_engine.time.sleep", return_value=None
        ):
            self.engine.step(context, object())
        self.assertTrue(self.engine.started)
        self.assertEqual(context.tasker.controller.clicks, [(1150, 620)])

    def test_new_challenge_clicks_select_general_card(self):
        items = [
            text_item("千里单骑", 100, 100),
            text_item("开始挑战", 1100, 600, 100, 30),
        ]
        context = FakeContext()
        with patch("mjsace.odyssey_engine.ocr_items", return_value=items), patch(
            "mjsace.odyssey_engine.template_boxes", return_value=[]
        ), patch("mjsace.odyssey_engine.time.sleep", return_value=None):
            self.engine.step(context, object())
        self.assertFalse(self.engine.started)
        self.assertEqual(context.tasker.controller.clicks, [_center(ODYSSEY_START_CARD_BOX)])
        self.assertEqual(self.engine.new_challenge_phase, "opening_selector")
        self.assertTrue(self.engine.new_challenge_preparing)

    def test_home_with_selected_general_clicks_start_button(self):
        start = text_item("开始挑战", 1000, 540, 120, 30)
        items = [
            text_item("千里单骑", 100, 100),
            start,
            text_item("战役属性", 1040, 340, 100, 30),
        ]
        context = FakeContext()
        self.engine.gift_claimed["cat1"].add("吕布")
        with patch("mjsace.odyssey_engine.ocr_items", return_value=items), patch(
            "mjsace.odyssey_engine.template_boxes", return_value=[]
        ), patch("mjsace.odyssey_engine.time.sleep", return_value=None):
            self.engine.step(context, object())
        self.assertTrue(self.engine.started)
        self.assertEqual(context.tasker.controller.clicks, [_center(start.box)])
        self.assertEqual(self.engine.gift_claimed["cat1"], set())
        self.assertEqual(self.engine.new_challenge_phase, "starting")

    def test_general_selector_search_flow_to_start(self):
        search_field = text_item("请输入文字", 920, 472, 100, 24)
        search_button = text_item("搜索", 1135, 470, 60, 30)
        general = text_item("吕布", 150, 540, 40, 25)
        selector_items = [
            text_item("千里单骑", 100, 100),
            text_item("武将选择", 500, 300),
            search_field,
            search_button,
            general,
        ]
        context = FakeContext()
        with patch("mjsace.odyssey_engine.ocr_items", return_value=selector_items), patch(
            "mjsace.odyssey_engine.template_boxes", return_value=[]
        ) as templates, patch("mjsace.odyssey_engine.time.sleep", return_value=None):
            self.engine.step(context, object())
            self.assertEqual(self.engine.new_challenge_phase, "input")
            self.assertEqual(context.tasker.controller.clicks[-1], _center(search_field.box))

            self.engine.step(context, object())
            self.assertEqual(self.engine.new_challenge_phase, "search")
            self.assertEqual(context.tasker.controller.inputs, ["吕布"])

            self.engine.step(context, object())
            self.assertEqual(self.engine.new_challenge_phase, "results")
            self.assertEqual(context.tasker.controller.clicks[-1], _center(search_button.box))

            self.engine.step(context, object())
            self.assertEqual(self.engine.new_challenge_phase, "selected")

            templates.return_value = [([1334, 419, 89, 71], 0.99)]
            self.engine.step(context, object())
            self.assertEqual(self.engine.new_challenge_phase, "ready_start")
            self.assertTrue(self.engine.general_selected)
            self.assertEqual(context.tasker.controller.clicks[-1], _center(ODYSSEY_EXIT_SELECTION_BOX))

            home_items = [
                text_item("千里单骑", 100, 100),
                text_item("开始挑战", 1100, 590, 100, 30),
            ]
            with patch(
                "mjsace.odyssey_engine.ocr_items", return_value=home_items
            ), patch(
                "mjsace.odyssey_engine.template_boxes",
                return_value=[([1334, 419, 89, 71], 0.99)],
            ):
                self.engine.step(context, object())
            self.assertTrue(self.engine.started)
            self.assertFalse(self.engine.new_challenge_preparing)
            self.assertEqual(self.engine.new_challenge_phase, "starting")

    def test_auto_loop_ignores_max_levels(self):
        items = [
            text_item("当前挑战：94层", 100, 100),
            text_item("千里单骑", 0, 0),
            text_item("结束挑战", 1000, 600),
            text_item("休息", 800, 150),
        ]
        self.engine.auto_loop = True
        self.engine.max_levels = 1
        context = FakeContext()
        with patch("mjsace.odyssey_engine.template_boxes", return_value=[]), patch(
            "mjsace.odyssey_engine.ocr_items", return_value=[]
        ), patch("mjsace.odyssey_engine.time.sleep", return_value=None):
            self.engine._handle_map(context, object(), items)
        self.assertFalse(self.engine.done)

    def test_map_node_needs_second_click(self):
        items = [
            text_item("当前挑战：94层", 100, 100),
            text_item("千里单骑", 0, 0),
            text_item("结束挑战", 1000, 600),
            text_item("休息", 800, 150),
        ]
        context = FakeContext()
        self.engine.last_screen = "map"
        self.engine.map_entered_at = 0
        self.engine.map_clicked_at = 0

        def fake_templates(_context, _image, name, **_kwargs):
            if name == "odyssey_battle.png":
                return [([710, 370, 26, 26], 0.99)]
            return []

        with patch("mjsace.odyssey_engine.ocr_items", return_value=items), patch(
            "mjsace.odyssey_engine.template_boxes", side_effect=fake_templates
        ), patch("mjsace.odyssey_engine.time.sleep", return_value=None):
            self.engine.step(context, object())
            self.assertIsNotNone(self.engine.map_selected)
            first_click = context.tasker.controller.clicks[0]
            self.engine.map_clicked_at = 0
            self.engine.step(context, object())
        self.assertEqual(len(context.tasker.controller.clicks), 2)
        self.assertEqual(context.tasker.controller.clicks[1], first_click)
        self.assertTrue(any("再次点击已选节点" in line for _level, line in self.session.lines))

    def test_reward_popup_closes_before_home_finishes(self):
        items = [
            text_item("千里单骑", 100, 100),
            text_item("开始挑战", 1100, 600, 100, 30),
            text_item("恭喜获得", 600, 150, 200, 40),
            text_item("点击空白处关闭", 600, 620, 200, 40),
        ]
        context = FakeContext()
        self.engine.started = True
        self.engine.seen_challenge = True
        with patch("mjsace.odyssey_engine.ocr_items", return_value=items), patch(
            "mjsace.odyssey_engine.time.sleep", return_value=None
        ):
            self.engine.step(context, object())
        self.assertFalse(self.engine.done)
        self.assertEqual(context.tasker.controller.clicks, [(700, 150)])

    def test_attribute_overlay_precedes_map(self):
        items = [
            text_item("当前挑战：13层", 100, 100),
            text_item("千里单骑", 0, 0),
            text_item("结束挑战", 1000, 600),
            text_item("休息", 800, 150),
            text_item("武将技能", 600, 120),
            text_item("武将信息", 1000, 120),
        ]
        context = FakeContext()
        self.engine.last_screen = "map"
        with patch("mjsace.odyssey_engine.ocr_items", return_value=items), patch(
            "mjsace.odyssey_engine.time.sleep", return_value=None
        ):
            self.engine.step(context, object())
        self.assertEqual(context.tasker.controller.clicks, [(658, 593)])

    def test_battle_skill_overlay_clicks_right_blank(self):
        items = [
            text_item("第1轮", 60, 50),
            text_item("武将技能", 600, 120),
            text_item("武将信息", 1000, 120),
            text_item("距离", 100, 550),
            text_item("整理", 900, 600),
        ]
        context = FakeContext()
        with patch("mjsace.odyssey_engine.ocr_items", return_value=items), patch(
            "mjsace.odyssey_engine.time.sleep", return_value=None
        ):
            self.engine.step(context, object())
        self.assertEqual(context.tasker.controller.clicks, [(1200, 500)])

    def test_map_selects_special_gouka_node(self):
        items = [
            text_item("当前挑战：3层", 100, 100),
            text_item("千里单骑", 0, 0),
            text_item("结束挑战", 1000, 600),
            text_item("休息", 800, 150),
        ]
        context = FakeContext()
        self.engine.last_screen = "map"
        self.engine.map_entered_at = 0
        self.engine.map_clicked_at = 0

        def fake_templates(_context, _image, name, **_kwargs):
            if name == "odyssey_node_gouka.png":
                return [([720, 244, 40, 33], 0.99)]
            return []

        with patch("mjsace.odyssey_engine.ocr_items", return_value=items), patch(
            "mjsace.odyssey_engine.template_boxes", side_effect=fake_templates
        ), patch("mjsace.odyssey_engine.time.sleep", return_value=None):
            self.engine.step(context, object())
        self.assertEqual(self.engine.map_selected["kind"], "gouka")
        self.assertEqual(context.tasker.controller.clicks, [(740, 260)])

    def test_map_priority_matches_source_event_order(self):
        priorities = {
            kind: priority
            for kind, _template, _threshold, _label, priority in ODYSSEY_MAP_SPECIAL_NODES
        }
        self.assertEqual(
            priorities,
            {
                "baqing": 1,
                "lubuwei": 2,
                "shichangshi": 3,
                "fufu": 4,
                "gouka": 5,
                "zhugeliang": 6,
                "fudai": 8,
                "zuoci": 9,
            },
        )

    def test_map_prefers_source_priority_over_higher_score(self):
        items = [
            text_item("当前挑战：23层", 100, 100),
            text_item("千里单骑", 0, 0),
            text_item("结束挑战", 1000, 600),
            text_item("休息", 800, 150),
        ]
        context = FakeContext()
        self.engine.last_screen = "map"
        self.engine.map_entered_at = 0
        self.engine.map_clicked_at = 0

        def fake_templates(_context, _image, name, **_kwargs):
            if name == "odyssey_node_baqing.png":
                return [([735, 266, 40, 33], 0.75)]
            if name == "odyssey_node_lubuwei.png":
                return [([735, 370, 40, 33], 0.99)]
            return []

        with patch("mjsace.odyssey_engine.ocr_items", return_value=items), patch(
            "mjsace.odyssey_engine.template_boxes", side_effect=fake_templates
        ), patch("mjsace.odyssey_engine.time.sleep", return_value=None):
            self.engine.step(context, object())
        self.assertEqual(self.engine.map_selected["kind"], "baqing")

    def test_map_does_not_select_generic_character(self):
        items = [
            text_item("当前挑战：23层", 100, 100),
            text_item("千里单骑", 0, 0),
            text_item("结束挑战", 1000, 600),
            text_item("休息", 800, 150),
        ]
        context = FakeContext()
        self.engine.last_screen = "map"
        self.engine.map_entered_at = 0
        self.engine.map_clicked_at = 0

        def fake_templates(_context, _image, name, **_kwargs):
            if name == "odyssey_character.png":
                return [([710, 370, 26, 26], 0.99)]
            return []

        with patch("mjsace.odyssey_engine.ocr_items", return_value=items), patch(
            "mjsace.odyssey_engine.template_boxes", side_effect=fake_templates
        ), patch("mjsace.odyssey_engine.time.sleep", return_value=None):
            self.engine.step(context, object())
        self.assertIsNone(self.engine.map_selected)
        self.assertEqual(context.tasker.controller.clicks, [])

    def test_event_battle_accepts_text_containing_yu(self):
        context = FakeContext()
        self.engine.in_event = True
        choices = [text_item("与周瑜、小乔战斗", 490, 550, 330, 50)]
        with patch("mjsace.odyssey_engine.ocr_items", return_value=choices), patch(
            "mjsace.odyssey_engine.time.sleep", return_value=None
        ):
            self.assertTrue(self.engine._special_event(context, object(), []))
        self.assertEqual(context.tasker.controller.clicks[-1], _center([490, 550, 330, 50]))

    def test_event_battle_can_resume_without_map_state(self):
        context = FakeContext()
        self.engine.in_event = False
        choices = [text_item("与周瑜、小乔战斗", 490, 550, 330, 50)]
        with patch("mjsace.odyssey_engine.ocr_items", return_value=choices), patch(
            "mjsace.odyssey_engine.time.sleep", return_value=None
        ):
            self.assertTrue(self.engine._special_event(context, object(), []))
        self.assertEqual(context.tasker.controller.clicks[-1], _center([490, 550, 330, 50]))

    def test_huodui_option_order_matches_source(self):
        context = FakeContext()
        self.engine.in_event = True
        choices = [
            text_item(ODYSSEY_HUODUI_OPTIONS[1], 100, 550, 120, 30),
            text_item(ODYSSEY_HUODUI_OPTIONS[0], 300, 550, 120, 30),
        ]
        with patch("mjsace.odyssey_engine.ocr_items", return_value=choices), patch(
            "mjsace.odyssey_engine.time.sleep", return_value=None
        ):
            self.assertTrue(self.engine._special_event(context, object(), []))
        self.assertEqual(
            context.tasker.controller.clicks[-1],
            _center(choices[1].box),
        )

    def test_map_accepts_source_zhugeliang_at_default_threshold(self):
        items = [
            text_item("当前挑战：22层", 100, 100),
            text_item("千里单骑", 0, 0),
            text_item("结束挑战", 1000, 600),
            text_item("休息", 800, 150),
        ]
        context = FakeContext()
        self.engine.last_screen = "map"
        self.engine.map_entered_at = 0
        self.engine.map_clicked_at = 0

        def fake_templates(_context, _image, name, threshold=0.8, **_kwargs):
            if name == "odyssey_node_zhugeliang.png" and 0.72 >= threshold:
                return [([715, 480, 40, 33], 0.72)]
            return []

        with patch("mjsace.odyssey_engine.ocr_items", return_value=items), patch(
            "mjsace.odyssey_engine.template_boxes", side_effect=fake_templates
        ), patch("mjsace.odyssey_engine.time.sleep", return_value=None):
            self.engine.step(context, object())
        self.assertEqual(self.engine.map_selected["kind"], "zhugeliang")

    def test_main_page_navigation_clicks_campaign_then_odyssey(self):
        context = FakeContext()

        def fake_ocr(_context, _image, roi=None):
            if roi == ODYSSEY_GAME_ODYSSEY_ROI:
                return []
            if roi == ODYSSEY_GAME_LOGIN_ROI:
                return []
            if roi == ODYSSEY_GAME_BATTLE_ROI:
                return [text_item("战役", 900, 330, 80, 40)]
            return []

        with patch("mjsace.odyssey_engine.ocr_items", side_effect=fake_ocr), patch(
            "mjsace.odyssey_engine.time.sleep", return_value=None
        ):
            self.assertTrue(self.engine._game_main_navigation(context, object()))
        self.assertEqual(context.tasker.controller.clicks[-1], _center([900, 330, 80, 40]))

        def fake_menu_ocr(_context, _image, roi=None):
            if roi == ODYSSEY_GAME_ODYSSEY_ROI:
                return [text_item("千里单骑", 420, 330, 120, 40)]
            return []

        context.tasker.controller.clicks.clear()
        with patch("mjsace.odyssey_engine.ocr_items", side_effect=fake_menu_ocr), patch(
            "mjsace.odyssey_engine.time.sleep", return_value=None
        ):
            self.assertTrue(self.engine._game_main_navigation(context, object()))
        self.assertEqual(context.tasker.controller.clicks[-1], _center([420, 330, 120, 40]))

    def test_main_page_navigation_falls_back_to_full_ocr_menu(self):
        context = FakeContext()
        items = [text_item("千里单骑", 220, 400, 140, 40)]
        with patch("mjsace.odyssey_engine.ocr_items", return_value=[]), patch(
            "mjsace.odyssey_engine.time.sleep", return_value=None
        ):
            self.assertTrue(
                self.engine._game_main_navigation(context, object(), items)
            )
        self.assertEqual(context.tasker.controller.clicks[-1], _center([220, 400, 140, 40]))

    def test_main_page_navigation_handles_login(self):
        context = FakeContext()

        def fake_ocr(_context, _image, roi=None):
            if roi == ODYSSEY_GAME_LOGIN_ROI:
                return [text_item("点击登录", 600, 500, 120, 40)]
            return []

        with patch("mjsace.odyssey_engine.ocr_items", side_effect=fake_ocr), patch(
            "mjsace.odyssey_engine.time.sleep", return_value=None
        ):
            self.assertTrue(self.engine._game_main_navigation(context, object()))
        self.assertEqual(context.tasker.controller.clicks[-1], _center([600, 500, 120, 40]))

    def test_fufu_event_precedes_gift_detail(self):
        items = [
            text_item("偶遇朏朏", 600, 120, 240, 45),
            text_item("我来帮你", 570, 200, 180, 40),
            text_item("讨价还价", 570, 340, 180, 40),
            text_item("快睡午觉", 570, 480, 180, 40),
            text_item("请选择一项赠礼", 560, 650, 240, 40),
        ]
        context = FakeContext()
        self.engine.in_event = True
        with patch("mjsace.odyssey_engine.ocr_items", return_value=items), patch(
            "mjsace.odyssey_engine.time.sleep", return_value=None
        ):
            self.engine.step(context, object())
        self.assertIsNone(self.engine.gift_pending)
        self.assertEqual(context.tasker.controller.clicks[-1], _center(items[1].box))

    def test_shichangshi_event_precedes_gift_detail(self):
        items = [
            text_item("十二阉人", 600, 120, 160, 40),
            text_item("十常侍的蛊惑一", 600, 200, 240, 40),
            text_item("你无法获得太平百钱，之后翻倍获得", 600, 250, 350, 35),
            text_item("十常侍的蛊惑二", 600, 330, 240, 40),
            text_item("十常侍的蛊惑三", 600, 460, 240, 40),
            text_item("请选择一项蛊惑", 560, 650, 240, 40),
        ]
        context = FakeContext()
        self.engine.in_event = True
        with patch("mjsace.odyssey_engine.ocr_items", return_value=items), patch(
            "mjsace.odyssey_engine.time.sleep", return_value=None
        ):
            self.engine.step(context, object())
        self.assertIsNone(self.engine.gift_pending)
        self.assertEqual(context.tasker.controller.clicks[-1], (306, 345))

    def test_special_events_use_source_click_order(self):
        context = FakeContext()
        cases = [
            (["选择事件"], "选择事件"),
            (["选择武将"], "选择武将"),
            (["拒绝投喂", "停止转动"], "拒绝投喂"),
            (["我来帮你", "讨价还价"], "我来帮你"),
            (["随机一项战役", "两项"], "随机一项战役"),
        ]
        with patch("mjsace.odyssey_engine.time.sleep", return_value=None):
            for labels, expected in cases:
                context.tasker.controller.clicks.clear()
                items = [text_item(label, 100 + i * 150, 300, 120, 35) for i, label in enumerate(labels)]
                self.assertTrue(self.engine._special_event(context, object(), items))
                self.assertEqual(context.tasker.controller.clicks[-1], _center(items[labels.index(expected)].box))

    def test_remaining_special_events_and_fudai_choices(self):
        context = FakeContext()
        # 诸葛亮：点占星术士时使用源码固定目标
        with patch("mjsace.odyssey_engine.time.sleep", return_value=None):
            self.assertTrue(
                self.engine._special_event(
                    context, object(), [text_item("占星术士", 700, 180, 200, 40)]
                )
            )
        self.assertEqual(context.tasker.controller.clicks[-1], _center([886, 295, 81, 116]))

        # 十常侍：默认走战斗分支
        context.tasker.controller.clicks.clear()
        with patch("mjsace.odyssey_engine.time.sleep", return_value=None):
            self.assertTrue(
                self.engine._special_event(
                    context, object(), [text_item("十常侍的蛊惑", 500, 200, 200, 40)]
                )
            )
        self.assertEqual(context.tasker.controller.clicks[-1], _center([241, 296, 130, 99]))

        # 关闭战斗后选择蛊惑选项
        self.engine.fight_shichangshi = False
        context.tasker.controller.clicks.clear()
        items = [
            text_item("十常侍的蛊惑", 500, 200, 200, 40),
            text_item("你无法打出桃", 500, 300, 200, 35),
        ]
        with patch("mjsace.odyssey_engine.time.sleep", return_value=None):
            self.assertTrue(self.engine._special_event(context, object(), items))
        self.assertEqual(context.tasker.controller.clicks[-1], _center(items[1].box))

        # 福袋类事件选项：只从事件选项区域选择
        self.engine.in_event = True
        context.tasker.controller.clicks.clear()
        with patch(
            "mjsace.odyssey_engine.ocr_items",
            return_value=[text_item("一个空摊子", 300, 550, 160, 35)],
        ), patch("mjsace.odyssey_engine.time.sleep", return_value=None):
            self.assertTrue(self.engine._special_event(context, object(), []))
        self.assertEqual(context.tasker.controller.clicks[-1], _center([300, 550, 160, 35]))

    def test_shop_buys_lubu_token_after_bag(self):
        context = FakeContext()
        self.engine.shop_active = True
        self.engine.shop_bought = True
        shop_items = [
            text_item("信物专区", 500, 100),
            text_item("行囊", 800, 200, 80, 30),
            text_item("吕布信物", 900, 200, 120, 35),
        ]
        with patch("mjsace.odyssey_engine.ocr_items", return_value=shop_items), patch(
            "mjsace.odyssey_engine.time.sleep", return_value=None
        ):
            self.engine.step(context, object())
        self.assertEqual(self.engine.shop_pending, "token")
        self.assertEqual(len(context.tasker.controller.clicks), 1)
        popup_items = [
            text_item("购买", 600, 100),
            text_item("吕布信物", 500, 200),
            text_item("取消", 700, 470),
            text_item("20购买", 500, 470, 140, 40),
        ]
        with patch("mjsace.odyssey_engine.ocr_items", return_value=popup_items), patch(
            "mjsace.odyssey_engine.time.sleep", return_value=None
        ):
            self.engine.step(context, object())
        self.assertTrue(self.engine.shop_bought_token)
        self.assertEqual(self.engine.shop_pending, "")
        self.assertEqual(len(context.tasker.controller.clicks), 2)

    def test_shop_buy_bag_then_confirm_exit(self):
        context = FakeContext()
        current = {"items": []}

        def fake_ocr(_context, _image, _roi=None, **_kwargs):
            return current["items"]

        with patch("mjsace.odyssey_engine.ocr_items", side_effect=fake_ocr), patch(
            "mjsace.odyssey_engine.time.sleep", return_value=None
        ):
            current["items"] = [
                text_item("信物专区", 500, 100),
                text_item("武将牌专区", 500, 300),
                text_item("行囊", 800, 200, 80, 30),
            ]
            self.engine.step(context, object())
            current["items"] = [
                text_item("购买", 600, 100),
                text_item("行囊", 500, 200),
                text_item("限购:1", 500, 240),
                text_item("取消", 700, 470),
                text_item("20购买", 500, 470, 140, 40),
            ]
            self.engine.step(context, object())
            self.assertTrue(self.engine.shop_bought)
            current["items"] = [
                text_item("是否结束购买?", 600, 350),
                text_item("确认", 500, 470, 120, 40),
                text_item("取消", 700, 470, 120, 40),
                text_item("信物专区", 500, 100),
            ]
            self.engine.step(context, object())
        clicks = context.tasker.controller.clicks
        self.assertEqual(len(clicks), 3)
        self.assertEqual(clicks[-1], (560, 490))
        self.assertTrue(any("确认结束购买并离开商店" in line for _level, line in self.session.lines))

    def test_gift_selection_and_reward_priority(self):
        context = FakeContext()
        full = {"items": [text_item("请选择接受谁的赠礼?", 500, 650)]}

        def fake_ocr(_context, _image, roi=None, **_kwargs):
            if roi == GENERAL_LIST_ROI:
                return [
                    text_item("张角赠礼", 200, 500, 100, 50),
                    text_item("步练师赠礼", 500, 500, 100, 50),
                ]
            if roi == GIFT_TITLE_ROI:
                return [text_item("张角赠礼", 600, 120, 180, 40)]
            if roi == REWARD_PANEL_ROI:
                return [
                    text_item("武将牌", 550, 200),
                    text_item("驰援", 550, 330),
                    text_item("资助", 550, 450),
                ]
            return full["items"]

        with patch("mjsace.odyssey_engine.ocr_items", side_effect=fake_ocr), patch(
            "mjsace.odyssey_engine.time.sleep", return_value=None
        ):
            self.engine.step(context, object())
            self.assertEqual(self.engine.gift_pending["category"], "cat1")
            full["items"] = [
                text_item("张角赠礼", 600, 120),
                text_item("请选择一项赠礼?", 500, 650),
            ]
            self.engine.step(context, object())
        self.assertEqual(self.engine.gift_pending["clicked"], "资助")
        self.assertIn("张角", self.engine.gift_claimed["cat1"])
        self.assertEqual(context.tasker.controller.clicks[-1], (600, 465))

    def test_home_after_challenge_starts_next_loop(self):
        items = [
            text_item("千里单骑", 100, 100),
            text_item("开始挑战", 1100, 600, 100, 30),
        ]
        self.engine.started = True
        self.engine.seen_challenge = True
        self.engine.daily_done = True
        self.engine.gift_claimed["cat1"].add("吕布")
        context = FakeContext()
        with patch("mjsace.odyssey_engine.ocr_items", return_value=items), patch(
            "mjsace.odyssey_engine.time.sleep", return_value=None
        ):
            self.engine.step(context, object())
        self.assertFalse(self.engine.done)
        self.assertFalse(self.engine.started)
        self.assertFalse(self.engine.daily_done)
        self.assertEqual(self.engine.gift_claimed["cat1"], set())
        self.assertEqual(context.tasker.controller.clicks, [_center(ODYSSEY_START_CARD_BOX)])

    def test_home_continue_still_resumes_after_challenge(self):
        items = [
            text_item("千里单骑", 100, 100),
            text_item("继续挑战", 1100, 600, 100, 40),
        ]
        self.engine.started = True
        self.engine.seen_challenge = True
        context = FakeContext()
        with patch("mjsace.odyssey_engine.ocr_items", return_value=items), patch(
            "mjsace.odyssey_engine.time.sleep", return_value=None
        ):
            self.engine.step(context, object())
        self.assertFalse(self.engine.done)
        self.assertEqual(context.tasker.controller.clicks, [(1150, 620)])

    @patch("mjsace.odyssey_engine.ocr_items")
    @patch("mjsace.odyssey_engine.time.sleep", return_value=None)
    def test_daily_panel_trigger_and_claim_in_odyssey(self, _sleep, ocr):
        engine = self.engine
        engine.daily_enabled = True
        engine.daily_done = False
        engine.daily_skips = ["打出2张易"]
        engine.daily_tails = {"变"}
        context = FakeContext()

        ocr.return_value = [
            text_item("第1轮", 50, 50),
            text_item("装束", 700, 80),
            text_item("任务", 900, 80),
            text_item("设置", 1000, 80),
        ]
        engine.step(context, object())
        self.assertEqual(context.tasker.controller.clicks[-1], _center(DAILY_TASK_ICON))
        self.assertEqual(engine.daily_stage, "opening")

        panel = [text_item("任务", 50, 40), text_item("成就", 60, 150), text_item("每日04:00更新", 700, 650)]
        ocr.return_value = [*panel, text_item("领取奖励", 400, 400, 100, 30)]
        engine.step(context, object())
        self.assertEqual(context.tasker.controller.clicks[-1], (450, 415))

        ocr.return_value = panel
        engine.step(context, object())
        self.assertEqual(context.tasker.controller.clicks[-1], _center(DAILY_BACK_BUTTON))
        self.assertTrue(engine.daily_done)


if __name__ == "__main__":
    unittest.main()
