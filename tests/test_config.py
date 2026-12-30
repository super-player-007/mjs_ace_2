from __future__ import annotations

import unittest

from mjsace.config import Option, TaskSpec
from mjsace.tasks.basic import LAUNCH


class TaskSpecTests(unittest.TestCase):
    def test_defaults_and_unknown_key(self):
        spec = TaskSpec(
            id="x",
            name="示例",
            description="",
            options=(
                Option("count", "次数", "number", 3, minimum=1, maximum=10),
                Option("enabled", "启用", "switch", True),
            ),
        )
        values, errors = spec.normalize({"count": "5", "extra": 1})
        self.assertEqual(values, {"count": 5, "enabled": True})
        self.assertTrue(any("未知参数" in message for message in errors))

    def test_number_bounds(self):
        spec = TaskSpec(
            id="x",
            name="示例",
            description="",
            options=(Option("count", "次数", "number", 3, minimum=1, maximum=10),),
        )
        values, errors = spec.normalize({"count": 99})
        self.assertEqual(values["count"], 3)
        self.assertTrue(any("不能大于" in message for message in errors))

    def test_launch_requires_custom_package(self):
        values, errors = LAUNCH.normalize({"server": "自定义", "package": ""})
        self.assertTrue(errors)
        self.assertIn("必须填写包名", errors[0])
        values, errors = LAUNCH.normalize({"server": "自定义", "package": "com.example.game"})
        self.assertEqual(errors, [])
        self.assertEqual(values["package"], "com.example.game")

    def test_launch_server_choice(self):
        _, errors = LAUNCH.normalize({"server": "不存在的区服"})
        self.assertTrue(errors)


if __name__ == "__main__":
    unittest.main()
