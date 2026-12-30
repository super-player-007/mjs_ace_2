from __future__ import annotations

import unittest

from mjsace.graph import Flow, do_nothing, ocr
from mjsace.tasks import TASKS


class GraphTests(unittest.TestCase):
    def test_flow_entry_and_references(self):
        flow = Flow("x")
        start = flow.add("start", next=[flow.key("end")], timeout=1000)
        end = flow.add("end", recognition=ocr(["确认"]), action=do_nothing(), timeout=500)
        graph = flow.build()
        self.assertEqual(graph.entry, start)
        self.assertEqual(graph.validate(), [])
        self.assertIn(end, graph.nodes)

    def test_dangling_target_is_reported(self):
        flow = Flow("x")
        flow.add("start", next=["x.missing"], timeout=1000)
        errors = flow.build().validate()
        self.assertTrue(any("不存在" in message for message in errors))

    def test_all_registered_builders_validate(self):
        for task in TASKS:
            for values in [task.defaults()]:
                normal, errors = task.normalize(values)
                self.assertEqual(errors, [], task.name)
                if task.build:
                    graph = task.build(normal)
                    self.assertEqual(graph.validate(), [], task.name)


if __name__ == "__main__":
    unittest.main()
