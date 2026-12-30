from __future__ import annotations

import unittest
from types import SimpleNamespace

from mjsace.vision import template_boxes


class FakeContext:
    def __init__(self, detail):
        self.detail = detail

    def run_recognition_direct(self, *_args, **_kwargs):
        return self.detail


class VisionTests(unittest.TestCase):
    def test_template_below_threshold_is_not_returned(self):
        # 过滤结果为空时绝不能回退到 all_results（其中是没有过阈值的候选）。
        item = SimpleNamespace(box=(10, 20, 30, 40), score=0.51)
        detail = SimpleNamespace(filtered_results=[], all_results=[item])
        boxes = template_boxes(FakeContext(detail), image=object(), name="x.png", threshold=0.9)
        self.assertEqual(boxes, [])

    def test_template_filtered_results_are_returned(self):
        item = SimpleNamespace(box=(10, 20, 30, 40), score=0.93)
        detail = SimpleNamespace(filtered_results=[item], all_results=[])
        boxes = template_boxes(FakeContext(detail), image=object(), name="x.png", threshold=0.9)
        self.assertEqual(boxes, [([10, 20, 30, 40], 0.93)])


if __name__ == "__main__":
    unittest.main()
