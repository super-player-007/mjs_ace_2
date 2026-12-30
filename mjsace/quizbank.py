"""每日问对题库与匹配逻辑。

题库是用户导入的本地数据，不随程序分发。匹配方式与旧版保持一致：
以题目关键词为准，长关键词允许一个字的识别误差（数字除外），不按整题相似度猜。
"""

from __future__ import annotations

import difflib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

QUIZ_NUMERALS = set("0123456789一二三四五六七八九十两俩几半")


def normalize(text: Any) -> str:
    return "".join(
        ch
        for ch in str(text or "")
        if "\u4e00" <= ch <= "\u9fff" or (ch.isascii() and ch.isalnum())
    )


def _allow_one_edit(key: str, text: str) -> bool:
    """关键字能否在 text 里找到错 1 字或漏 1 字的对齐；数字不参与容错。"""
    key_len = len(key)
    text_len = len(text)

    for start in range(0, text_len - key_len + 1):
        mismatch = 0
        numeric_difference = False
        for offset in range(key_len):
            if text[start + offset] != key[offset]:
                if key[offset] in QUIZ_NUMERALS or text[start + offset] in QUIZ_NUMERALS:
                    numeric_difference = True
                    break
                mismatch += 1
                if mismatch > 1:
                    break
        if not numeric_difference and mismatch <= 1:
            return True

    shorter = key_len - 1
    for start in range(0, text_len - shorter + 1):
        key_index = 0
        skipped = False
        ok = True
        for pos in range(start, start + shorter):
            char = text[pos]
            if key_index < key_len and char == key[key_index]:
                key_index += 1
            elif not skipped and key_index + 1 < key_len and char == key[key_index + 1]:
                if key[key_index] in QUIZ_NUMERALS:
                    ok = False
                    break
                skipped = True
                key_index += 2
            else:
                ok = False
                break
        if ok and (skipped or key_index == key_len - 1):
            return True
    return False


def key_strength(key: str, text: str) -> int:
    """2=精确包含，1=允许错/漏 1 字，0=不命中。"""
    if not key or not text:
        return 0
    if key in text:
        return 2
    if len(key) >= 4 and not any(ch.isdigit() for ch in key) and _allow_one_edit(key, text):
        return 1
    return 0


def score_option(answer: str, option: str) -> float:
    normalized_answer = normalize(answer)
    normalized_option = normalize(option)
    if not normalized_answer or not normalized_option:
        return 0.0
    if normalized_answer == normalized_option:
        return 1.0
    if normalized_answer in normalized_option or normalized_option in normalized_answer:
        return 0.9
    return difflib.SequenceMatcher(None, normalized_answer, normalized_option).ratio()


@dataclass(frozen=True)
class QuizEntry:
    question: str
    answer: str
    keys: tuple[str, ...] = ()


@dataclass
class Match:
    entry: QuizEntry
    by_key: str
    strength: int


@dataclass
class QuizBank:
    path: Path
    entries: list[QuizEntry] = field(default_factory=list)
    error: str = ""

    def load(self) -> "QuizBank":
        self.entries = []
        self.error = ""
        if not self.path.exists():
            self.error = "还没有导入题库"
            return self
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            items = raw.get("entries") if isinstance(raw, dict) else raw
            if not isinstance(items, list):
                raise ValueError("题库缺少 entries 列表")
            for item in items:
                if not isinstance(item, dict):
                    continue
                question = str(item.get("q") or item.get("question") or "").strip()
                answer = str(item.get("a") or item.get("answer") or "").strip()
                keys_raw = item.get("keys") or []
                if isinstance(keys_raw, str):
                    keys = [part.strip() for part in keys_raw.split(",") if part.strip()]
                elif isinstance(keys_raw, Iterable):
                    keys = [str(part).strip() for part in keys_raw if str(part).strip()]
                else:
                    keys = []
                if question and answer:
                    self.entries.append(QuizEntry(question, answer, tuple(keys)))
            if not self.entries:
                self.error = "题库为空"
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            self.error = f"题库读取失败：{exc}"
        return self

    def matches(self, screen_text: str) -> list[Match]:
        normalized_screen = normalize(screen_text)
        if not normalized_screen or not self.entries:
            return []
        found: list[Match] = []
        for entry in self.entries:
            for key in entry.keys:
                normalized_key = normalize(key)
                strength = key_strength(normalized_key, normalized_screen)
                if strength:
                    found.append(Match(entry, normalized_key, strength))
                    break
        # 精确命中优先；同为精确时取更长的关键词（更具体）。
        found.sort(key=lambda item: (-item.strength, -len(item.by_key)))
        return found

    def match(self, screen_text: str) -> Match | None:
        found = self.matches(screen_text)
        return found[0] if found else None
