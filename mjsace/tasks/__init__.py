"""内置任务注册表：顺序就是界面默认展示顺序。"""

from __future__ import annotations

from ..config import TaskSpec
from .basic import LAUNCH, SCREENSHOT
from .gongxing import GONGXING
from .guild import GUILD_FOLLOW, GUILD_RUSH
from .mangshan import MANGSHAN
from .odyssey import ODYSSEY
from .quiz import QUIZ

TASKS: tuple[TaskSpec, ...] = (
    LAUNCH,
    GUILD_RUSH,
    ODYSSEY,
    GONGXING,
    MANGSHAN,
    GUILD_FOLLOW,
    QUIZ,
    SCREENSHOT,
)

TASK_BY_ID = {task.id: task for task in TASKS}


def get_task(task_id: str) -> TaskSpec:
    try:
        return TASK_BY_ID[task_id]
    except KeyError as exc:
        raise KeyError(f"未知任务：{task_id}") from exc
