"""流程图构建工具。

这里输出的是 MaaFramework 的节点结构，但业务层不直接编辑 JSON：

* 每个任务一个 Graph，节点名带任务前缀，便于日志和故障定位；
* OCR / 模板 / 点击等常用节点有小型构造函数；
* 构建后检查跳转目标，避免把不存在的节点写进 next。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence

SCREEN: tuple[int, int, int, int] = (0, 0, 1280, 720)
DEFAULT_TIMEOUT = 10_000

Recognizer = dict[str, Any]
Action = dict[str, Any]


def ocr(
    expected: Sequence[str],
    roi: Sequence[int] = SCREEN,
    *,
    order_by: str = "Expected",
    threshold: float | None = None,
) -> Recognizer:
    param: dict[str, Any] = {"roi": list(roi), "expected": list(expected), "order_by": order_by}
    if threshold is not None:
        param["threshold"] = threshold
    return {"type": "OCR", "param": param}


def template(
    name: str,
    roi: Sequence[int] = SCREEN,
    *,
    threshold: float = 0.85,
) -> Recognizer:
    return {
        "type": "TemplateMatch",
        "param": {"roi": list(roi), "template": [name], "threshold": threshold},
    }


def click(offset: tuple[int, int] | None = None) -> Action:
    action: dict[str, Any] = {"type": "Click"}
    if offset:
        action["param"] = {"target": [offset[0], offset[1], 0, 0]}
    return action


def do_nothing() -> Action:
    return {"type": "DoNothing"}


def custom_action(name: str, params: dict[str, Any] | None = None) -> Action:
    action: dict[str, Any] = {"type": "Custom", "param": {"custom_action": name}}
    if params:
        action["param"]["custom_action_param"] = params
    return action


def custom_recognition(name: str, params: dict[str, Any] | None = None) -> Recognizer:
    reco: dict[str, Any] = {"type": "Custom", "param": {"custom_recognition": name}}
    if params:
        reco["param"]["custom_recognition_param"] = params
    return reco


def add_node(graph: dict[str, Any], name: str, **fields: Any) -> str:
    node = {key: value for key, value in fields.items() if value is not None}
    if "next" in node and not node["next"]:
        node.pop("next")
    graph[name] = node
    return name


@dataclass
class Flow:
    """一个任务图的构造器。key 会自动加前缀，避免不同任务节点重名。"""

    prefix: str
    nodes: dict[str, Any] = field(default_factory=dict)
    labels: dict[str, str] = field(default_factory=dict)
    entry: str = ""

    def key(self, name: str) -> str:
        return f"{self.prefix}.{name}"

    def add(
        self,
        name: str,
        *,
        label: str = "",
        recognition: Recognizer | None = None,
        action: Action | None = None,
        next: Iterable[str] = (),
        timeout: int = DEFAULT_TIMEOUT,
        pre_delay: int = 0,
        post_delay: int = 0,
        on_error: Iterable[str] = (),
        max_hit: int | None = None,
        inverse: bool = False,
    ) -> str:
        key = self.key(name)
        next_list = list(next)
        if self.nodes:
            if not self.entry:
                self.entry = key
        else:
            self.entry = key
        add_node(
            self.nodes,
            key,
            recognition=recognition,
            action=action,
            next=next_list,
            timeout=timeout,
            pre_delay=pre_delay or None,
            post_delay=post_delay or None,
            on_error=list(on_error) or None,
            max_hit=max_hit,
            inverse=inverse or None,
        )
        self.labels[key] = label or name
        return key

    @property
    def graph_entry(self) -> str:
        if not self.entry:
            raise ValueError("空的任务图")
        return self.entry

    def build(self) -> "Graph":
        return Graph(self.graph_entry, self.nodes, self.labels)


@dataclass
class Graph:
    entry: str
    nodes: dict[str, Any]
    labels: dict[str, str] = field(default_factory=dict)

    def validate(self) -> list[str]:
        errors: list[str] = []
        if self.entry not in self.nodes:
            errors.append(f"入口节点不存在：{self.entry}")
        for name, node in self.nodes.items():
            for target in _targets(node.get("next")) + _targets(node.get("on_error")):
                if target not in self.nodes:
                    errors.append(f"{name} 跳转到不存在的节点：{target}")
            timeout = node.get("timeout")
            if timeout is not None and (not isinstance(timeout, int) or timeout <= 0):
                errors.append(f"{name} 的 timeout 必须是正整数")
        return errors


def _targets(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [item for item in value if isinstance(item, str) and not item.startswith("[")]
    return []
