import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from mjsace.guild_rush_engine import (
    BOT_POINT,
    CITY_CLOSE_POINT,
    CITY_ROW_X,
    CITY_ROW_Y,
    CITY_TARGET_POINT,
    CITY_PROTECTED_TOAST_ROI,
    DEFENSE_PANEL_ROI,
    GUILD_EXIT_POINT,
    GUILD_PANEL_CARDS,
    HOME_CAMPAIGN_POINT,
    GUILD_RECOMMEND_BUTTONS,
    JADE_CLOSE_POINT,
    PET_ICON_POINTS,
    PET_NAME_ROI,
    PLAYER_NAME_ROI,
    QINSHUAI_POINT,
    GuildRushStepEngine,
)
from mjsace.vision import TextItem


class FakeJob:
    done = True
    succeeded = True


class FakeController:
    def __init__(self):
        self.clicks: list[tuple[int, int]] = []
        self.inputs: list[str] = []
        self.swipes: list[tuple[int, ...]] = []

    def post_click(self, x, y):
        self.clicks.append((x, y))
        return FakeJob()

    def post_input_text(self, text):
        self.inputs.append(text)
        return FakeJob()

    def post_swipe(self, *args):
        self.swipes.append(tuple(args))
        return FakeJob()


class FakeContext:
    def __init__(self):
        self.tasker = SimpleNamespace(controller=FakeController())


class FakeSession:
    def __init__(self, root: Path, **values):
        self.root = root
        self.run_data = {"task_values": values}
        self.lines: list[tuple[str, str]] = []

    def log(self, level: str, text: str) -> None:
        self.lines.append((level, text))


def item(text: str, x: int = 0, y: int = 0, w: int = 100, h: int = 30) -> TextItem:
    return TextItem(text, [x, y, w, h])


class GuildRushTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def engine(self, **values):
        values.setdefault("attack_count", 3)
        values.setdefault("refresh_count", 1)
        values.setdefault("auto_loop", False)
        self.session = FakeSession(self.root, **values)
        return GuildRushStepEngine(self.session)

    @patch("mjsace.guild_rush_engine.ocr_items")
    @patch("mjsace.odyssey_engine.time.sleep", return_value=None)
    def test_city_modal_picks_first_unconquered_row(self, _sleep, ocr):
        engine = self.engine()
        context = FakeContext()
        ocr.return_value = [
            item("选择城池", 300, 80),
            item("设为目标", 650, 520),
            item("已成功掠夺", 500, 360, 120, 20),
        ]
        engine.step(context, object())
        self.assertEqual(context.tasker.controller.clicks, [(CITY_ROW_X, CITY_ROW_Y[0])])
        self.assertEqual(engine.city_phase, "check")
        engine.step(context, object())
        self.assertEqual(context.tasker.controller.clicks[-1], CITY_TARGET_POINT)
        self.assertTrue(engine.city_closing)
        engine.step(context, object())
        self.assertEqual(context.tasker.controller.clicks[-1], CITY_CLOSE_POINT)

    @patch("mjsace.guild_rush_engine.ocr_items")
    @patch("mjsace.odyssey_engine.time.sleep", return_value=None)
    def test_general_selection_uses_gongxing_panel_assignment(self, _sleep, ocr):
        engine = self.engine()
        context = FakeContext()
        ocr.return_value = [
            item("武将选择", 30, 20),
            item("请选择本局要使用的武将", 500, 600),
            item("亲率武将", 430, 540),
            item("确定", 260, 540),
        ]
        engine.step(context, object())
        self.assertEqual(context.tasker.controller.clicks[-1], QINSHUAI_POINT)
        self.assertTrue(engine.general_panel_open)

        ocr.return_value = [item("武将选择", 30, 20), item("确认", 650, 380, 80, 40)]
        engine.step(context, object())
        self.assertEqual(
            context.tasker.controller.clicks[-5:],
            [
                GUILD_PANEL_CARDS["middle"],
                GUILD_RECOMMEND_BUTTONS["middle"],
                GUILD_PANEL_CARDS["right"],
                GUILD_RECOMMEND_BUTTONS["right"],
                GUILD_PANEL_CARDS["left"],
            ],
        )
        self.assertEqual(engine.general_phase, "assigned")

        engine.step(context, object())
        self.assertEqual(context.tasker.controller.clicks[-1], (690, 400))
        self.assertFalse(engine.general_panel_open)
        self.assertTrue(engine.attack_pending)

    @patch("mjsace.guild_rush_engine.ocr_items")
    @patch("mjsace.odyssey_engine.time.sleep", return_value=None)
    def test_jade_distribution_is_cancelled(self, _sleep, ocr):
        engine = self.engine()
        context = FakeContext()
        ocr.return_value = [
            item("赤玉分配", 500, 120),
            item("确定", 650, 650),
        ]
        engine.step(context, object())
        self.assertEqual(context.tasker.controller.clicks[-1], JADE_CLOSE_POINT)
        self.assertFalse(
            engine._is_jade_modal([item("本局奖励"), item("赤玉"), item("待分配")])
        )
        self.assertTrue(engine._is_jade_modal([item("赤玉分配")]))

    @patch("mjsace.odyssey_engine.OdysseyStepEngine.step", return_value=None)
    @patch("mjsace.guild_rush_engine.ocr_items")
    @patch("mjsace.odyssey_engine.time.sleep", return_value=None)
    def test_battle_count_and_room_finish(self, _sleep, ocr, _base):
        engine = self.engine(attack_count=1)
        engine.attack_pending = True
        context = FakeContext()
        ocr.return_value = [item("完胜", 500, 400), item("点击空白处关闭", 500, 700)]
        engine.step(context, object())
        self.assertEqual(engine.attacks_done, 1)
        self.assertTrue(engine.finish_when_room)

        ocr.return_value = [
            item("已成功掠夺", 300, 400),
            item("更换", 450, 430),
            item("出征", 1100, 600, 100, 40),
        ]
        engine.step(context, object())
        self.assertTrue(engine.done)

    @patch("mjsace.odyssey_engine.OdysseyStepEngine.step", return_value=None)
    @patch("mjsace.guild_rush_engine.ocr_items")
    @patch("mjsace.odyssey_engine.time.sleep", return_value=None)
    def test_auto_loop_resets_attack_count(self, _sleep, ocr, _base):
        engine = self.engine(attack_count=1, auto_loop=True)
        engine.attack_pending = True
        context = FakeContext()
        ocr.return_value = [
            item("已成功掠夺", 300, 400),
            item("更换", 450, 430),
            item("出征", 1100, 600, 100, 40),
        ]
        engine.step(context, object())
        self.assertFalse(engine.done)
        self.assertFalse(engine.finish_when_room)
        self.assertEqual(engine.attacks_done, 0)

    @patch("mjsace.odyssey_engine.OdysseyStepEngine.step", return_value=None)
    @patch("mjsace.guild_rush_engine.ocr_items")
    @patch("mjsace.odyssey_engine.time.sleep", return_value=None)
    def test_finish_waits_for_jade_cancel(self, _sleep, ocr, _base):
        engine = self.engine(attack_count=1)
        engine.attack_pending = True
        context = FakeContext()
        ocr.return_value = [item("完胜", 500, 400)]
        engine.step(context, object())
        self.assertTrue(engine.finish_when_room)
        ocr.return_value = [
            item("赤玉分配", 500, 120),
            item("确定", 650, 650),
            item("出征", 1100, 600),
            item("更换", 450, 430),
        ]
        engine.step(context, object())
        self.assertEqual(context.tasker.controller.clicks[-1], JADE_CLOSE_POINT)
        self.assertFalse(engine.done)
        ocr.return_value = [
            item("已成功掠夺", 300, 400),
            item("更换", 450, 430),
            item("出征", 1100, 600),
        ]
        engine.step(context, object())
        self.assertTrue(engine.done)

    @patch("mjsace.guild_rush_engine.ocr_items")
    @patch("mjsace.odyssey_engine.time.sleep", return_value=None)
    def test_no_room_item_finishes_clearly(self, _sleep, ocr):
        engine = self.engine()
        context = FakeContext()
        ocr.return_value = [
            item("创建房间", 1000, 660),
            item("房间名称", 700, 200),
            item("房间密码", 700, 240),
            item("请输入", 900, 240),
            item("物品数量不足", 900, 300),
        ]
        engine.step(context, object())
        self.assertTrue(engine.done)
        self.assertEqual(context.tasker.controller.clicks, [])
        self.assertTrue(any("物品不足" in line for _level, line in self.session.lines))

    @patch("mjsace.guild_rush_engine.ocr_items")
    @patch("mjsace.odyssey_engine.time.sleep", return_value=None)
    def test_switch_to_odyssey_at_time_reached(self, _sleep, ocr):
        engine = self.engine(
            attack_count=1,
            switch_to_odyssey=True,
            switch_time="00:00",
            pet2_enabled=False,
            pet3_enabled=False,
        )
        context = FakeContext()
        ocr.return_value = [item("出征", 1100, 600), item("更换", 450, 430)]
        engine.step(context, object())
        self.assertEqual(context.tasker.controller.clicks[-1], GUILD_EXIT_POINT)
        self.assertEqual(engine.switch_stage, "route")

        engine.switch_action_at = 0.0
        ocr.return_value = [item("创建房间", 800, 760), item("查找房间", 1000, 760)]
        engine.step(context, object())
        self.assertEqual(context.tasker.controller.clicks[-1], GUILD_EXIT_POINT)

        engine.switch_action_at = 0.0
        ocr.return_value = [item("我的公会", 100, 70), item("成员", 500, 230)]
        engine.step(context, object())
        self.assertEqual(context.tasker.controller.clicks[-1], GUILD_EXIT_POINT)

        engine.switch_action_at = 0.0
        ocr.return_value = [item("战役", 800, 380), item("竞技", 500, 380), item("房间", 650, 380)]
        engine.step(context, object())
        self.assertEqual(context.tasker.controller.clicks[-1], HOME_CAMPAIGN_POINT)

        engine.switch_action_at = 0.0
        ocr.return_value = [
            item("千里单骑", 200, 430, 160, 30),
            item("龚行天罚", 400, 430),
            item("武侯讲武", 600, 430),
        ]
        engine.step(context, object())
        self.assertEqual(context.tasker.controller.clicks[-1], (280, 445))

        engine.switch_action_at = 0.0
        ocr.return_value = [item("千里单骑", 500, 80), item("继续挑战", 1000, 600)]
        engine.step(context, object())
        self.assertTrue(engine.done)
        self.assertTrue(any("千里单骑" in line for _level, line in self.session.lines))

    @patch("mjsace.guild_rush_engine.ocr_items")
    @patch("mjsace.odyssey_engine.time.sleep", return_value=None)
    def test_switch_from_campaign_is_not_mistaken_for_home(self, _sleep, ocr):
        engine = self.engine(
            attack_count=1,
            switch_to_odyssey=True,
            switch_time="00:00",
            pet2_enabled=False,
            pet3_enabled=False,
        )
        context = FakeContext()
        ocr.return_value = [
            item("战役", 800, 380),
            item("自选身份-房间邀请", 500, 470),
            item("千里单骑", 200, 430, 160, 30),
            item("龚行天罚", 400, 430),
        ]
        engine.step(context, object())
        self.assertEqual(context.tasker.controller.clicks[-1], (280, 445))

    @patch("mjsace.guild_rush_engine.ocr_items")
    @patch("mjsace.odyssey_engine.time.sleep", return_value=None)
    def test_city_list_second_page_and_refresh(self, _sleep, ocr):
        engine = self.engine(attack_count=2, refresh_count=0, pet2_enabled=False, pet3_enabled=False)
        context = FakeContext()
        ocr.return_value = [item("选择城池", 300, 80), item("设为目标", 650, 520)]
        engine.city_modal_active = True
        engine.city_phase = ""
        engine.city_page = 0
        engine.city_rejected = {0, 1, 2, 3, 4}
        engine.step(context, object())
        self.assertEqual(engine.city_page, 1)
        self.assertEqual(len(context.tasker.controller.swipes), 1)
        self.assertEqual(context.tasker.controller.clicks, [])
        engine.city_rejected = {0, 1, 2, 3, 4}
        engine.step(context, object())
        self.assertTrue(engine.done)

    @patch("mjsace.guild_rush_engine.ocr_items")
    @patch("mjsace.odyssey_engine.time.sleep", return_value=None)
    def test_protected_toast_rejects_city(self, _sleep, ocr):
        engine = self.engine(attack_count=2, pet2_enabled=False, pet3_enabled=False)
        context = FakeContext()
        engine.attack_check_until = time.time() + 10
        engine.current_target_name = "九天橙邑"
        room = [item("出征", 1100, 600, 100, 40), item("更换", 450, 430)]
        ocr.return_value = room
        ocr.side_effect = lambda _context, _image, roi=None, **_kwargs: (
            [item("该城池处于保护期")] if roi == CITY_PROTECTED_TOAST_ROI else room
        )
        engine.step(context, object())
        self.assertTrue(engine.force_city_change)
        self.assertIn("九天橙邑", engine.city_rejected_names)
        self.assertEqual(context.tasker.controller.clicks, [])
        engine.step(context, object())
        self.assertEqual(context.tasker.controller.clicks[-1], (500, 445))

    @patch("mjsace.guild_rush_engine.ocr_items")
    @patch("mjsace.odyssey_engine.time.sleep", return_value=None)
    def test_city_skip_rules(self, _sleep, ocr):
        engine = self.engine(
            skip_players="坏玩家",
            skip_generals="周勃",
            skip_combos="张飞,曹植;陈宫,吕布;",
            pet2_enabled=False,
            pet3_enabled=False,
        )
        context = FakeContext()
        state = {"player": "", "defenders": []}

        def fake(_context, _image, roi=None, **_kwargs):
            if roi == PLAYER_NAME_ROI:
                return [item(state["player"])]
            if roi == DEFENSE_PANEL_ROI:
                return [item(name) for name in state["defenders"]]
            return []

        with patch("mjsace.guild_rush_engine.ocr_items", side_effect=fake):
            state["player"] = "坏玩家"
            self.assertIn("屏蔽玩家", engine._city_blocked_reason(context, object(), []))
            state["player"] = "好人"
            state["defenders"] = ["周勃", "曹操", "刘备"]
            self.assertIn("屏蔽武将", engine._city_blocked_reason(context, object(), []))
            state["defenders"] = ["张飞", "曹植", "刘备"]
            self.assertIn("屏蔽组合将", engine._city_blocked_reason(context, object(), []))
            state["defenders"] = ["陈宫", "吕布", "刘备"]
            self.assertIn("屏蔽组合将", engine._city_blocked_reason(context, object(), []))
            state["defenders"] = ["张飞", "刘备", "曹操"]
            self.assertEqual(engine._city_blocked_reason(context, object(), []), "")
            self.assertTrue(
                engine._city_blocked_reason(context, object(), [item("该城池处于保护期")])
            )

    @patch("mjsace.guild_rush_engine.ocr_items")
    @patch("mjsace.odyssey_engine.time.sleep", return_value=None)
    def test_double_rations_clicks_max_before_attack(self, _sleep, ocr):
        engine = self.engine(attack_count=2, pet2_enabled=False, pet3_enabled=False)
        context = FakeContext()
        ocr.return_value = [item("出征", 1100, 600, 100, 40), item("最大", 1100, 650, 60, 30)]
        engine.step(context, object())
        self.assertEqual(context.tasker.controller.clicks[-1], (1130, 665))
        self.assertTrue(engine.rations_set)
        engine.step(context, object())
        self.assertEqual(context.tasker.controller.clicks[-1], (1150, 620))

    @patch("mjsace.odyssey_engine.OdysseyStepEngine.step", return_value=None)
    @patch("mjsace.guild_rush_engine.ocr_items")
    @patch("mjsace.odyssey_engine.time.sleep", return_value=None)
    def test_room_with_conquered_city_changes_city(self, _sleep, ocr, _base):
        engine = self.engine()
        context = FakeContext()
        ocr.return_value = [
            item("已成功掠夺", 300, 400),
            item("更换", 450, 430),
            item("出征", 1100, 600, 100, 40),
        ]
        engine.step(context, object())
        self.assertEqual(context.tasker.controller.clicks[-1], (500, 445))
        self.assertTrue(any("胜利后更换城池" in line for _level, line in self.session.lines))

    @patch("mjsace.odyssey_engine.OdysseyStepEngine.step", return_value=None)
    @patch("mjsace.guild_rush_engine.ocr_items")
    @patch("mjsace.odyssey_engine.time.sleep", return_value=None)
    def test_after_battle_changes_city_and_skips_old_target(self, _sleep, ocr, _base):
        engine = self.engine(attack_count=2)
        engine.attacks_done = 1
        engine.after_battle = True
        context = FakeContext()
        ocr.return_value = [
            item("出征", 1100, 600, 100, 40),
            item("更换", 450, 430),
            item("九天橙邑", 280, 370, 100, 20),
        ]
        engine.step(context, object())
        self.assertEqual(context.tasker.controller.clicks[-1], (500, 445))
        self.assertFalse(engine.after_battle)
        self.assertEqual(engine.current_target_name, "九天橙邑")

        ocr.return_value = [
            item("选择城池", 300, 80),
            item("设为目标", 650, 520),
            item("九天橙邑", 440, 224, 80, 20),
            item("勇道", 440, 283, 50, 20),
            item("已成功掠夺", 440, 341, 100, 20),
        ]
        engine.step(context, object())
        self.assertEqual(context.tasker.controller.clicks[-1], (CITY_ROW_X, CITY_ROW_Y[1]))
        engine.step(context, object())
        self.assertEqual(context.tasker.controller.clicks[-1], CITY_TARGET_POINT)
        self.assertEqual(engine.current_target_name, "勇道")

    @patch("mjsace.guild_rush_engine.ocr_items")
    @patch("mjsace.odyssey_engine.time.sleep", return_value=None)
    def test_lobby_create_button_is_clicked(self, _sleep, ocr):
        engine = self.engine(pet2_enabled=False, pet3_enabled=False)
        context = FakeContext()
        ocr.return_value = [
            item("创建房间", 900, 600, 150, 40),
            item("查找房间", 700, 600, 150, 40),
        ]
        engine.step(context, object())
        self.assertEqual(context.tasker.controller.clicks[-1], (975, 620))

    @patch("mjsace.guild_rush_engine.ocr_items")
    @patch("mjsace.odyssey_engine.time.sleep", return_value=None)
    def test_create_dialog_password_and_button(self, _sleep, ocr):
        engine = self.engine(room_password="a", pet2_enabled=False, pet3_enabled=False)
        context = FakeContext()
        ocr.return_value = [
            item("创建房间", 700, 100, 120, 40),
            item("房间密码", 600, 210),
            item("请输入1-6位数作为密码", 720, 210, 200, 30),
            item("创建房间", 760, 500, 180, 40),
        ]
        engine.step(context, object())
        self.assertEqual(context.tasker.controller.inputs, ["a"])
        self.assertTrue(engine.password_entered)
        ocr.return_value = [
            item("创建房间", 700, 100, 120, 40),
            item("房间名称", 600, 220),
            item("房间密码", 600, 250),
            item("a", 720, 250),
            item("创建房间", 760, 500, 180, 40),
            item("创建房间", 760, 720, 180, 40),
        ]
        engine.step(context, object())
        self.assertEqual(context.tasker.controller.clicks[-1], (850, 520))
        self.assertFalse(any("a" == line for _level, line in self.session.lines))

    @patch("mjsace.guild_rush_engine.ocr_items")
    @patch("mjsace.odyssey_engine.time.sleep", return_value=None)
    def test_room_adds_bots_then_opens_partner_picker(self, _sleep, ocr):
        engine = self.engine(pet2_enabled=True, pet3_enabled=False, pet2_name="朏朏")
        context = FakeContext()
        ocr.return_value = [item("邀请好友", 500, 200), item("出征", 1000, 600)]
        engine.step(context, object())
        self.assertEqual(context.tasker.controller.clicks[-1], BOT_POINT)

        ocr.return_value = [
            item("灵智", 500, 200),
            item("更换伙伴", 450, 450, 120, 30),
            item("出征", 1000, 600),
        ]
        engine.step(context, object())
        self.assertEqual(context.tasker.controller.clicks[-1], (510, 465))

    @patch("mjsace.guild_rush_engine.ocr_items")
    @patch("mjsace.odyssey_engine.time.sleep", return_value=None)
    def test_pet_picker_scans_by_name_and_replaces(self, _sleep, ocr):
        engine = self.engine(pet2_enabled=True, pet3_enabled=False, pet2_name="朏朏")
        context = FakeContext()
        picker = [
            item("更换伙伴", 500, 80),
            item("一号位", 200, 230),
            item("二号位", 200, 280),
            item("三号位", 200, 330),
            item("确定", 650, 500, 80, 40),
            item("命盘等级 64级", 900, 220),
        ]
        current = {"name": ""}

        def fake_ocr(_context, _image, roi=None, **_kwargs):
            if roi == PET_NAME_ROI:
                return [item(current["name"], 900, 180, 100, 30)]
            return picker

        with patch("mjsace.guild_rush_engine.ocr_items", side_effect=fake_ocr):
            engine.step(context, object())  # 选择二号位页签
            self.assertEqual(context.tasker.controller.clicks[-1], (288, 256))
            engine.step(context, object())  # 点第一个图标
            self.assertEqual(context.tasker.controller.clicks[-1], PET_ICON_POINTS[0])
            current["name"] = "憨批"
            engine.step(context, object())  # 读到憨批，不匹配
            self.assertEqual(engine.pet_phase, "scan")
            engine.step(context, object())  # 点第二个图标
            self.assertEqual(context.tasker.controller.clicks[-1], PET_ICON_POINTS[1])
            current["name"] = "朏朏"
            engine.step(context, object())  # 读到朏朏
            self.assertEqual(engine.pet_phase, "replace")
            engine.step(context, object())  # 点替换
            self.assertEqual(context.tasker.controller.clicks[-1], (690, 520))
            engine.step(context, object())  # 替换完成，等待下一步关闭
            self.assertEqual(engine.pet_index, 1)
            engine.step(context, object())  # 关闭更换伙伴
            self.assertEqual(context.tasker.controller.clicks[-1], CITY_CLOSE_POINT)
            self.assertTrue(engine.pets_done)


if __name__ == "__main__":
    unittest.main()
