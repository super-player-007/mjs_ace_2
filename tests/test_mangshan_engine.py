import unittest
from pathlib import Path
from types import SimpleNamespace
from tempfile import TemporaryDirectory

from mjsace.mangshan_engine import MangshanStepEngine
from mjsace.tasks.mangshan import MANGSHAN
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
    def __init__(self, root: Path, **values):
        self.root = root
        self.run_data = {"task_values": values}
        self.lines: list[tuple[str, str]] = []

    def log(self, level: str, text: str) -> None:
        self.lines.append((level, text))


def item(text: str, x: int = 0, y: int = 0, w: int = 100, h: int = 30) -> TextItem:
    return TextItem(text, [x, y, w, h])


class MangshanEngineTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def engine(self, **values):
        self.session = FakeSession(self.root, **values)
        return MangshanStepEngine(self.session)

    def test_task_defaults(self):
        defaults = MANGSHAN.defaults()
        self.assertEqual(defaults["difficulty"], "挑战")
        self.assertEqual(defaults["ai_pet"], "乌角鲨")
        self.assertEqual(defaults["battle_choice"], "驰突金墉")
        self.assertTrue(defaults["auto_loop"])

    def test_qinshuai_selection_sequence(self):
        engine = self.engine()
        context = FakeContext()
        engine._handle_selection(context)
        self.assertEqual(
            context.tasker.controller.clicks,
            [(1218, 452), (900, 260), (335, 397), (760, 260), (940, 422)],
        )
        self.assertTrue(engine.selection_done)
        self.assertTrue(engine.battle_started)

    def test_ai_pet_is_selected_by_name_and_picker_closed(self):
        engine = self.engine(ai_pet="乌角鲨")
        context = FakeContext()
        engine._handle_pet_picker(
            context, [item("乌角鲨", 730, 535, 50, 20), item("选择伙伴", 500, 420, 100, 30)]
        )
        self.assertTrue(engine.pet_done)
        self.assertEqual(len(context.tasker.controller.clicks), 2)
        self.assertEqual(context.tasker.controller.clicks[-1], (620, 250))

    def test_battle_choice_defaults_to_chitu(self):
        engine = self.engine()
        context = FakeContext()
        items = [
            item("是否驰援金墉城", 500, 250, 300, 30),
            item("驰突金墉", 400, 430, 160, 40),
            item("决胜邙山", 700, 430, 160, 40),
        ]
        self.assertTrue(engine._handle_battle_choice(context, items))
        self.assertEqual(context.tasker.controller.clicks, [(480, 450)])

    def test_mode_entry_clicks_create_room(self):
        engine = self.engine()
        context = FakeContext()
        engine._handle_mode_entry(context)
        self.assertEqual(context.tasker.controller.clicks, [(995, 628)])


if __name__ == "__main__":
    unittest.main()
