"""任务和参数的定义。

任务不再由外部的 interface.json 描述，每个任务都是一个 TaskSpec：

* options 决定界面表单和值校验；
* build(values) 生成这个任务本次运行的流程图；
* validate(values) 处理跨字段规则（例如点将位互斥）。

界面、HTTP API 和命令行都从同一份 TaskSpec 取信息。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Literal

OptionType = Literal["text", "number", "switch", "select", "multiselect"]


@dataclass(frozen=True)
class Option:
    key: str
    label: str
    type: OptionType
    default: Any
    help: str = ""
    choices: tuple[tuple[str, str], ...] = ()
    minimum: int | None = None
    maximum: int | None = None
    placeholder: str = ""
    multiline: bool = False
    secret: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "type": self.type,
            "default": self.default,
            "help": self.help,
            "choices": [{"value": value, "label": label} for value, label in self.choices],
            "minimum": self.minimum,
            "maximum": self.maximum,
            "placeholder": self.placeholder,
            "multiline": self.multiline,
            "secret": self.secret,
        }


@dataclass(frozen=True)
class TaskSpec:
    id: str
    name: str
    description: str
    options: tuple[Option, ...] = ()
    build: Callable[[dict[str, Any]], Any] | None = None
    validate: Callable[[dict[str, Any]], list[str]] | None = None
    ready: bool = False

    def defaults(self) -> dict[str, Any]:
        return {option.key: _copy(option.default) for option in self.options}

    def normalize(self, raw: dict[str, Any] | None) -> tuple[dict[str, Any], list[str]]:
        """返回规范化后的值和校验错误。缺失字段补默认值，未知字段报错。"""
        raw = raw if isinstance(raw, dict) else {}
        errors: list[str] = []
        known = {option.key for option in self.options}
        for key in raw:
            if key not in known:
                errors.append(f"未知参数：{key}")

        values: dict[str, Any] = {}
        for option in self.options:
            value = raw.get(option.key, _copy(option.default))
            normalized, message = _normalize_value(option, value)
            if message:
                errors.append(message)
            values[option.key] = normalized

        if self.validate:
            errors.extend(self.validate(values))
        return values, list(dict.fromkeys(errors))

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "options": [option.as_dict() for option in self.options],
            "ready": self.ready,
        }


def _copy(value: Any) -> Any:
    if isinstance(value, list):
        return list(value)
    if isinstance(value, dict):
        return dict(value)
    return value


def _normalize_value(option: Option, value: Any) -> tuple[Any, str | None]:
    if option.type == "switch":
        if isinstance(value, bool):
            return value, None
        if isinstance(value, str):
            lowered = value.strip().lower()
            if lowered in ("1", "true", "yes", "on", "是", "开"):
                return True, None
            if lowered in ("0", "false", "no", "off", "否", "关", ""):
                return False, None
        if isinstance(value, (int, float)) and value in (0, 1):
            return bool(value), None
        return _copy(option.default), f"「{option.label}」必须是开关值"

    if option.type == "select":
        allowed = {choice[0] for choice in option.choices}
        if value not in allowed:
            return _copy(option.default), f"「{option.label}」不在可选项内"
        return value, None

    if option.type == "multiselect":
        if isinstance(value, str):
            items = [part.strip() for part in value.split(",") if part.strip()]
        elif isinstance(value, Iterable) and not isinstance(value, (dict, bytes)):
            items = [str(item) for item in value]
        else:
            return [], f"「{option.label}」必须是多选列表"
        allowed = {choice[0] for choice in option.choices}
        unknown = [item for item in items if item not in allowed]
        if unknown:
            return list(dict.fromkeys(items)), f"「{option.label}」包含未知选项：{', '.join(unknown)}"
        return list(dict.fromkeys(items)), None

    if option.type == "number":
        if isinstance(value, bool):
            parsed: int | None = None
        elif isinstance(value, int):
            parsed = value
        elif isinstance(value, float) and value.is_integer():
            parsed = int(value)
        elif isinstance(value, str):
            try:
                parsed = int(value.strip())
            except ValueError:
                parsed = None
        else:
            parsed = None
        if parsed is None:
            return _copy(option.default), f"「{option.label}」必须是整数"
        if option.minimum is not None and parsed < option.minimum:
            return _copy(option.default), f"「{option.label}」不能小于 {option.minimum}"
        if option.maximum is not None and parsed > option.maximum:
            return _copy(option.default), f"「{option.label}」不能大于 {option.maximum}"
        return parsed, None

    # text
    if value is None:
        text = ""
    else:
        text = str(value).strip()
    if len(text) > 2000:
        return text[:2000], f"「{option.label}」过长"
    return text, None


def require_one_of(values: dict[str, Any], keys: Iterable[str], label: str) -> list[str]:
    enabled = [key for key in keys if values.get(key)]
    if len(enabled) == 1:
        return []
    return [f"「{label}」必须且只能启用一个"]


def require_positive(value: int, label: str, *, allow_zero: bool = False) -> list[str]:
    if allow_zero and value == 0:
        return []
    if value <= 0:
        return [f"「{label}」必须大于 0"]
    return []


@dataclass
class TaskConfig:
    task_id: str
    enabled: bool = False
    values: dict[str, Any] = field(default_factory=dict)
