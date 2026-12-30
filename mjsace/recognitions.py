"""进程内注册的自定义识别器。

每日问对的判定与旧版一致：只按题目关键词查表，长关键词允许一个字的 OCR
误差（数字除外），选项按答案文字得分，低于阈值的宁可不答。
"""

from __future__ import annotations

from typing import Any, TYPE_CHECKING

from maa.custom_recognition import CustomRecognition
from maa.pipeline import JOCR, JRecognitionType

from .quizbank import QuizBank, normalize, score_option
from .quizui import (
    MIN_OPTION_SCORE,
    OPTION_SLOTS,
    OPTIONS_ROI,
    QUESTION_ROI,
)

if TYPE_CHECKING:
    from .session import Session


def _pairs(reco: Any) -> list[tuple[str, list[int]]]:
    results: list[tuple[str, list[int]]] = []

    def push(item: Any) -> None:
        text = getattr(item, "text", "") or (item.get("text", "") if isinstance(item, dict) else "")
        box = getattr(item, "box", None) or (item.get("box") if isinstance(item, dict) else None)
        if text:
            results.append((str(text), list(box) if box else [0, 0, 0, 0]))

    for item in list(getattr(reco, "filtered_results", None) or []):
        push(item)
    if results:
        return results
    for attr in ("all_results", "detail"):
        raw = getattr(reco, attr, None)
        if isinstance(raw, dict):
            for item in list(raw.get("all") or []):
                push(item)
        elif raw:
            for item in list(raw):
                push(item)
    if not results:
        best = getattr(reco, "best_result", None)
        if best is not None:
            push(best)
    return results


def _merge_box(boxes: list[list[int]]) -> list[int] | None:
    valid = [box for box in boxes if len(box) >= 4 and box[2] > 0 and box[3] > 0]
    if not valid:
        return None
    x0 = min(box[0] for box in valid)
    y0 = min(box[1] for box in valid)
    x1 = max(box[0] + box[2] for box in valid)
    y1 = max(box[1] + box[3] for box in valid)
    return [x0, y0, x1 - x0, y1 - y0]


class QuizAnswerRecognition(CustomRecognition):
    def __init__(self, session: "Session"):
        super().__init__()
        self.session = session

    def _read(self, context, image, roi) -> list[tuple[str, list[int]]]:
        reco = context.run_recognition_direct(
            JRecognitionType.OCR,
            JOCR(roi=list(roi), expected=[]),
            image,
        )
        return _pairs(reco) if reco else []

    def _once(self, key: str, level: str, text: str) -> None:
        if not self.session.run_data.get(key):
            self.session.run_data[key] = True
            self.session.log(level, text)

    def _stop(self, context, reason: str) -> None:
        self.session.log("WARN", f"[Quiz] {reason}，停止任务")
        try:
            context.tasker.post_stop()
        except Exception:  # noqa: BLE001
            pass

    def analyze(self, context, argv: CustomRecognition.AnalyzeArg):
        image = argv.image
        if image is None or not getattr(image, "size", 0):
            self._once("quiz_no_image", "WARN", "[Quiz] 截图失败，本次跳过判定")
            return None

        bank = QuizBank(self.session.root / "quiz" / "answers.json").load()
        if not bank.entries:
            self._once("quiz_bank_empty", "ERROR", f"[Quiz] {bank.error or '题库为空'}；请先导入题库")
            self._stop(context, bank.error or "题库为空")
            return None

        question_pairs = self._read(context, image, QUESTION_ROI)
        raw_question = "".join(text for text, _box in question_pairs)
        screen_norm = normalize(raw_question)
        state = self.session.run_data
        if not screen_norm:
            self._once("quiz_no_text", "WARN", "[Quiz] 题干区未识别到文字")
            return None
        if "开启" in screen_norm and len(screen_norm) <= 12:
            self._once("quiz_open_page", "INFO", "[Quiz] 题干区是「开启」入口，尚未进入答题")
            return None

        # 四个选项分别识别，避免相邻按钮被 OCR 合成一个框、点击落在两个按钮中间。
        slot_items: list[tuple[str, list[int]]] = []
        x, y, width, height = OPTIONS_ROI
        step = width // OPTION_SLOTS
        for index in range(OPTION_SLOTS):
            left = x + index * step
            right = x + width if index == OPTION_SLOTS - 1 else left + step
            pairs = self._read(context, image, (left, y, right - left, height))
            text = "".join(item for item, _box in pairs).strip()
            if not text:
                continue
            box = _merge_box([box for _text, box in pairs]) or [left, y, right - left, height]
            slot_items.append((text, box))
        option_texts = [text for text, _box in slot_items]

        matches = bank.matches(screen_norm)
        if not matches:
            if screen_norm == state.get("quiz_unmatched"):
                state["quiz_unmatched_count"] = state.get("quiz_unmatched_count", 0) + 1
            else:
                state["quiz_unmatched"] = screen_norm
                state["quiz_unmatched_count"] = 1
                self.session.log(
                    "WARN",
                    f"[Quiz] 题库未收录：{raw_question} ／ "
                    f"{' / '.join(option_texts) or '（未识别到选项）'}",
                )
            count = state.get("quiz_unmatched_count", 0)
            if count >= 3:
                state["quiz_unmatched"] = None
                state["quiz_unmatched_count"] = 0
                self._stop(context, "同一道未收录题连续判定 3 次")
            return None

        hit = matches[0]
        if len(matches) > 1:
            self.session.log(
                "WARN",
                "[Quiz] 多个关键词同时命中，取最具体的「"
                + hit.by_key
                + "」（另有："
                + "、".join(item.by_key for item in matches[1:3])
                + "）",
            )
        state["quiz_unmatched"] = None
        state["quiz_unmatched_count"] = 0

        # 点击后题目没有翻页（点击被吞、需要二次确认）时，避免死循环。
        if screen_norm == state.get("quiz_last"):
            state["quiz_repeat"] = state.get("quiz_repeat", 0) + 1
            if state["quiz_repeat"] >= 2:
                state["quiz_last"] = None
                state["quiz_repeat"] = 0
                self._stop(context, "同一题连续判定 3 次未翻页")
                return None
        else:
            state["quiz_repeat"] = 0
        state["quiz_last"] = screen_norm

        answer = hit.entry.answer
        best_text = ""
        best_box: list[int] | None = None
        best_score = 0.0
        for text, box in slot_items:
            score = score_option(answer, text)
            if score > best_score:
                best_score = score
                best_text = text
                best_box = box
        self.session.log(
            "INFO",
            f"[Quiz] 题目命中关键词「{hit.by_key}」；答案「{answer}」；"
            f"选项「{best_text or '未识别'}」得分 {best_score:.2f}",
        )
        if best_box is None or best_score < MIN_OPTION_SCORE:
            self.session.log("WARN", "[Quiz] 选项里没有与题库答案一致的项，本轮不点")
            return None
        return self.AnalyzeResult(
            box=tuple(best_box[:4]),
            detail={"key": hit.by_key, "answer": answer, "picked": best_text},
        )
