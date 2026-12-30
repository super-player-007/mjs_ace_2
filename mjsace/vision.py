"""在自定义识别/动作里直接调用 OCR 和模板匹配的小工具。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Sequence

from maa.pipeline import JOCR, JRecognitionType, JTemplateMatch

SCREEN = (0, 0, 1280, 720)


@dataclass
class TextItem:
    text: str
    box: list[int]


def _result_box(item: Any) -> list[int] | None:
    box = getattr(item, "box", None)
    if box is None and isinstance(item, dict):
        box = item.get("box")
    if box is None:
        return None
    values = [int(v) for v in box[:4]]
    return values if len(values) == 4 else None


def ocr_items(
    context: Any,
    image: Any,
    roi: Sequence[int] = SCREEN,
    *,
    expected: Sequence[str] = (),
    order_by: str = "Expected",
) -> list[TextItem]:
    reco = context.run_recognition_direct(
        JRecognitionType.OCR,
        JOCR(roi=list(roi), expected=list(expected), order_by=order_by),
        image,
    )
    if not reco:
        return []
    results = list(getattr(reco, "filtered_results", None) or [])
    if not results:
        results = list(getattr(reco, "all_results", None) or [])
    items: list[TextItem] = []
    for item in results:
        text = str(getattr(item, "text", "") or "")
        box = _result_box(item)
        if text and box:
            items.append(TextItem(text, box))
    if not items:
        best = getattr(reco, "best_result", None)
        if best is not None:
            text = str(getattr(best, "text", "") or "")
            box = _result_box(best)
            if text and box:
                items.append(TextItem(text, box))
    return items


def template_boxes(
    context: Any,
    image: Any,
    name: str,
    *,
    roi: Sequence[int] = SCREEN,
    threshold: float = 0.8,
) -> list[tuple[list[int], float]]:
    try:
        reco = context.run_recognition_direct(
            JRecognitionType.TemplateMatch,
            JTemplateMatch(roi=list(roi), template=[name], threshold=threshold),
            image,
        )
    except Exception:  # noqa: BLE001 - 模板缺失或框架不支持时按未命中
        return []
    if not reco:
        return []
    # 模板匹配只认经过阈值过滤的结果；all_results 里是未达阈值的候选，
    # 回退过去会在地图云纹/文字上产生大量 0.5 分的假节点。
    results = list(getattr(reco, "filtered_results", None) or [])
    out: list[tuple[list[int], float]] = []
    for item in results:
        box = _result_box(item)
        if box:
            out.append((box, float(getattr(item, "score", 0.0) or 0.0)))
    return out
