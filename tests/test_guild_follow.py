import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from mjsace.guild_follow_engine import (
    BATTLE_RESULT_TARGET,
    DEFAULT_SELECT_TARGETS,
    POINT2_OPEN,
    POINT2_SELECT,
    POINT3_OPEN,
    POINT3_SELECT,
    GuildFollowStepEngine,
)
from mjsace.odyssey_engine import _center
from mjsace.vision import TextItem


class FakeJob:
    done = True
    succeeded = True


class FakeController:
    def __init__(self):
        self.clicks: list[tuple[int, int]] = []

    def post_click(self, x, y):
        self.clicks.append((x, y))
        return FakeJob()


class FakeContext:
    def __init__(self):
        self.tasker = SimpleNamespace(controller=FakeController())


class FakeSession:
    def __init__(self, root: Path, point2: bool = False, point3: bool = False):
        self.root = root
        self.run_data = {
            "task_values": {"point2": point2, "point3": point3},
        }
        self.lines: list[tuple[str, str]] = []

    def log(self, level: str, text: str) -> None:
        self.lines.append((level, text))


def item(text: str, x: int = 0, y: int = 0, w: int = 100, h: int = 30) -> TextItem:
    return TextItem(text, [x, y, w, h])


class GuildFollowTagTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def engine(self, point2=False, point3=False):
        self.session = FakeSession(self.root, point2=point2, point3=point3)
        return GuildFollowStepEngine(self.session)

    @patch("mjsace.guild_follow_engine.ocr_items")
    @patch("mjsace.odyssey_engine.time.sleep", return_value=None)
    def test_room_prepare_is_clicked(self, _sleep, ocr):
        engine = self.engine()
        context = FakeContext()
        ocr.return_value = [item("准备", 1410, 775, 80, 40)]
        engine.step(context, object())
        self.assertEqual(context.tasker.controller.clicks, [(1450, 795)])
        self.assertTrue(any("点击公会战准备" in line for _level, line in self.session.lines))

    @patch("mjsace.guild_follow_engine.ocr_items")
    @patch("mjsace.odyssey_engine.time.sleep", return_value=None)
    def test_default_selection_clicks_three_cards_and_confirm(self, _sleep, ocr):
        engine = self.engine()
        context = FakeContext()
        ocr.return_value = [
            item("请选择本局要使用的武将", 500, 430),
            item("武将选择", 50, 30),
            item("确定", 220, 435, 48, 23),
        ]
        engine.step(context, object())
        expected = [_center(target) for target in DEFAULT_SELECT_TARGETS] + [(244, 446)]
        self.assertEqual(context.tasker.controller.clicks, expected)
        self.assertEqual(engine.selection_phase, "done")

    @patch("mjsace.guild_follow_engine.ocr_items")
    @patch("mjsace.odyssey_engine.time.sleep", return_value=None)
    def test_point2_selection_uses_source_targets(self, _sleep, ocr):
        engine = self.engine(point2=True)
        context = FakeContext()
        ocr.return_value = [item("请选择本局要使用的武将", 500, 430), item("确定", 220, 435)]
        engine.step(context, object())
        self.assertEqual(context.tasker.controller.clicks[-1], _center(POINT2_OPEN))

        ocr.return_value = [item("确认", 500, 380), item("确定", 220, 435)]
        engine.step(context, object())
        self.assertEqual(context.tasker.controller.clicks[-1], _center(POINT2_SELECT))
        self.assertEqual(engine.selection_phase, "point2_select")

    @patch("mjsace.guild_follow_engine.ocr_items")
    @patch("mjsace.odyssey_engine.time.sleep", return_value=None)
    def test_point3_selection_uses_source_targets(self, _sleep, ocr):
        engine = self.engine(point3=True)
        context = FakeContext()
        ocr.return_value = [item("请选择本局要使用的武将", 500, 430), item("确定", 220, 435)]
        engine.step(context, object())
        self.assertEqual(context.tasker.controller.clicks[-1], _center(POINT3_OPEN))

        ocr.return_value = [item("确认", 900, 380), item("确定", 220, 435)]
        engine.step(context, object())
        self.assertEqual(context.tasker.controller.clicks[-1], _center(POINT3_SELECT))
        self.assertEqual(engine.selection_phase, "point3_select")

    @patch("mjsace.guild_follow_engine.ocr_items")
    @patch("mjsace.odyssey_engine.time.sleep", return_value=None)
    def test_result_and_lobby_end(self, _sleep, ocr):
        engine = self.engine()
        context = FakeContext()
        ocr.return_value = [item("攻方胜利", 600, 200)]
        engine.step(context, object())
        self.assertEqual(context.tasker.controller.clicks[-1], _center(BATTLE_RESULT_TARGET))

        ocr.return_value = [item("守方胜利", 600, 200)]
        engine.step(context, object())
        self.assertEqual(context.tasker.controller.clicks[-1], _center(BATTLE_RESULT_TARGET))

        ocr.return_value = [item("创建房间", 100, 700), item("查找房间", 500, 700)]
        engine.step(context, object())
        self.assertTrue(engine.done)


if __name__ == "__main__":
    unittest.main()
