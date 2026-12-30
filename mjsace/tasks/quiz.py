"""每日问对任务定义（限时活动；入口和流程与旧版一致）。"""

from __future__ import annotations

from typing import Any

from ..config import TaskSpec
from ..graph import Flow, click, custom_recognition, ocr
from ..quizui import NO_TICKET_ROI, OPEN_ROI, REWARD_ROI


def build_quiz(_values: dict[str, Any]):
    flow = Flow("quiz")
    open_node = flow.key("open")
    answer_node = flow.key("answer")
    reward_node = flow.key("reward")
    empty_node = flow.key("empty")

    # 入口节点只负责等待：已经在题目页就答题，在入口页就点「开启」。
    flow.add(
        "start",
        label="每日问对入口",
        next=[open_node, answer_node],
        timeout=20_000,
    )
    flow.add(
        "open",
        label="开启每日问对",
        recognition=ocr(["开启"], OPEN_ROI),
        action=click(),
        next=[answer_node],
        on_error=[empty_node],
        timeout=15_000,
    )
    flow.add(
        "answer",
        label="识别题目并选择答案",
        recognition=custom_recognition("mjs.quiz_answer"),
        action=click(),
        post_delay=550,
        next=[reward_node],
        timeout=15_000,
    )
    flow.add(
        "reward",
        label="关闭答对提示",
        recognition=ocr(["点击空白处关闭", "点击空白"], REWARD_ROI),
        action=click(),
        next=[answer_node, open_node, reward_node],
        timeout=15_000,
    )
    flow.add(
        "empty",
        label="问对券用完",
        recognition=ocr(["0"], NO_TICKET_ROI),
        action={"type": "StopTask"},
        timeout=15_000,
    )
    return flow.build()


QUIZ = TaskSpec(
    id="quiz",
    name="每日问对",
    description=(
        "限时活动，在每日问对入口页使用。流程与旧版一致：点「开启」→ 读题干和四个选项 → "
        "按关键词从本地题库找答案并点击 → 关闭答对提示。题库未收录时会停下并保留画面，不猜答案。"
    ),
    build=build_quiz,
    ready=True,
)
