from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from mjsace.quizbank import QuizBank, key_strength, normalize, score_option


class QuizBankTests(unittest.TestCase):
    def test_normalize_keeps_text_and_digits(self):
        self.assertEqual(normalize("汉文帝，刘恒！8"), "汉文帝刘恒8")

    def test_keyword_matching(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "answers.json"
            path.write_text(
                json.dumps(
                    {
                        "entries": [
                            {"q": "汉文帝刘恒登基后，对众臣论功行赏，谁功居第一？", "a": "周勃", "keys": ["汉文帝"]},
                            {"q": "左慈戏耍曹操的时候变成过以下哪种动物？", "a": "羊", "keys": ["左慈戏"]},
                        ]
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            bank = QuizBank(path).load()
            self.assertEqual(len(bank.entries), 2)
            self.assertEqual(bank.match("汉文帝刘恒登基后对众臣论功行赏谁功居第一").entry.answer, "周勃")
            self.assertEqual(bank.match("左慈戏耍曹操的时候变成过哪种动物").entry.answer, "羊")
            self.assertIsNone(bank.match("完全无关的一道题"))

    def test_long_keyword_tolerates_one_ocr_error(self):
        self.assertEqual(key_strength("汉文帝刘恒", "汉文帝刘怕"), 1)
        self.assertEqual(key_strength("打出16张杀", "打出15张杀"), 0)

    def test_option_scoring(self):
        self.assertEqual(score_option("周勃", "周勃"), 1.0)
        self.assertGreater(score_option("周勃", "周勃将军"), 0.8)
        self.assertLess(score_option("周勃", "周亚夫"), 0.6)


if __name__ == "__main__":
    unittest.main()
