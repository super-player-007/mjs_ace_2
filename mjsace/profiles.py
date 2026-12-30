"""配置方案持久化。

一个方案保存任务顺序、启用状态和每个任务的参数。写入先落临时文件再替换，
并保留一份 .bak，避免断电或崩溃时把唯一一份配置写坏。
"""

from __future__ import annotations

import json
import os
import shutil
import threading
import uuid
from pathlib import Path
from typing import Any

from .config import TaskConfig
from .tasks import TASKS, TASK_BY_ID

SCHEMA_VERSION = 1


def default_task_entry(task_id: str) -> dict[str, Any]:
    spec = TASK_BY_ID[task_id]
    return {"task_id": task_id, "enabled": False, "values": spec.defaults()}


def default_profile(profile_id: str = "default", name: str = "默认方案") -> dict[str, Any]:
    return {
        "id": profile_id,
        "name": name,
        "tasks": [default_task_entry(task.id) for task in TASKS],
    }


def default_store() -> dict[str, Any]:
    return {
        "version": SCHEMA_VERSION,
        "active": "default",
        "profiles": [default_profile()],
    }


def normalize_profile(raw: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """校正一个方案。未知任务丢弃，缺失任务补齐，参数按 TaskSpec 规范化。"""
    errors: list[str] = []
    profile_id = str(raw.get("id") or uuid.uuid4().hex[:8])
    name = str(raw.get("name") or "未命名方案").strip()[:80] or "未命名方案"
    raw_tasks = raw.get("tasks") if isinstance(raw.get("tasks"), list) else []
    seen: set[str] = set()
    ordered: list[dict[str, Any]] = []

    for item in raw_tasks:
        if not isinstance(item, dict):
            errors.append("方案里有无法识别的任务项")
            continue
        task_id = str(item.get("task_id") or "")
        spec = TASK_BY_ID.get(task_id)
        if spec is None:
            errors.append(f"方案里有未知任务：{task_id or '（空）'}")
            continue
        if task_id in seen:
            errors.append(f"方案里重复出现任务：{spec.name}")
            continue
        seen.add(task_id)
        values, value_errors = spec.normalize(item.get("values"))
        if value_errors:
            errors.extend(f"{spec.name}：{message}" for message in value_errors)
        ordered.append(
            {
                "task_id": task_id,
                "enabled": bool(item.get("enabled", False)),
                "values": values,
            }
        )

    for spec in TASKS:
        if spec.id not in seen:
            ordered.append(default_task_entry(spec.id))

    return {"id": profile_id, "name": name, "tasks": ordered}, errors


class ProfileStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.RLock()
        self._data: dict[str, Any] = default_store()

    def load(self) -> dict[str, Any]:
        with self._lock:
            if not self.path.exists():
                self._data = default_store()
                self._write()
                return self._data
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                data = self._normalize_store(raw)
            except (OSError, json.JSONDecodeError, ValueError):
                if self.path.exists():
                    shutil.copy2(self.path, self.path.with_suffix(".corrupt.json"))
                data = default_store()
            self._data = data
            self._write()
            return self._data

    def _normalize_store(self, raw: dict[str, Any]) -> dict[str, Any]:
        profiles_raw = raw.get("profiles") if isinstance(raw, dict) else None
        if not isinstance(profiles_raw, list) or not profiles_raw:
            raise ValueError("没有方案")
        profiles: list[dict[str, Any]] = []
        seen: set[str] = set()
        for item in profiles_raw:
            if not isinstance(item, dict):
                continue
            profile, _errors = normalize_profile(item)
            if profile["id"] in seen:
                profile["id"] = uuid.uuid4().hex[:8]
            seen.add(profile["id"])
            profiles.append(profile)
        if not profiles:
            raise ValueError("方案为空")
        active = str(raw.get("active") or "")
        if active not in {profile["id"] for profile in profiles}:
            active = profiles[0]["id"]
        return {"version": SCHEMA_VERSION, "active": active, "profiles": profiles}

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return json.loads(json.dumps(self._data, ensure_ascii=False))

    def active_profile(self) -> dict[str, Any]:
        with self._lock:
            for profile in self._data["profiles"]:
                if profile["id"] == self._data["active"]:
                    return json.loads(json.dumps(profile, ensure_ascii=False))
            return json.loads(json.dumps(self._data["profiles"][0], ensure_ascii=False))

    def select(self, profile_id: str) -> dict[str, Any]:
        with self._lock:
            if not any(p["id"] == profile_id for p in self._data["profiles"]):
                raise KeyError("方案不存在")
            self._data["active"] = profile_id
            self._write()
            return self.snapshot()

    def upsert(self, raw: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
        with self._lock:
            profile, errors = normalize_profile(raw)
            if errors:
                return self.snapshot(), errors
            for index, existing in enumerate(self._data["profiles"]):
                if existing["id"] == profile["id"]:
                    self._data["profiles"][index] = profile
                    break
            else:
                self._data["profiles"].append(profile)
            self._data["active"] = profile["id"]
            self._write()
            return self.snapshot(), []

    def create(self, name: str = "新方案") -> dict[str, Any]:
        with self._lock:
            name = name.strip()[:80] or "新方案"
            profile = default_profile(uuid.uuid4().hex[:8], name)
            self._data["profiles"].append(profile)
            self._data["active"] = profile["id"]
            self._write()
            return self.snapshot()

    def rename(self, profile_id: str, name: str) -> dict[str, Any]:
        with self._lock:
            name = name.strip()[:80]
            if not name:
                raise ValueError("方案名不能为空")
            for profile in self._data["profiles"]:
                if profile["id"] == profile_id:
                    profile["name"] = name
                    self._write()
                    return self.snapshot()
            raise KeyError("方案不存在")

    def delete(self, profile_id: str) -> dict[str, Any]:
        with self._lock:
            if len(self._data["profiles"]) <= 1:
                raise ValueError("至少保留一个方案")
            before = len(self._data["profiles"])
            self._data["profiles"] = [p for p in self._data["profiles"] if p["id"] != profile_id]
            if len(self._data["profiles"]) == before:
                raise KeyError("方案不存在")
            if self._data["active"] == profile_id:
                self._data["active"] = self._data["profiles"][0]["id"]
            self._write()
            return self.snapshot()

    def _write(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(".tmp")
        text = json.dumps(self._data, ensure_ascii=False, indent=2)
        temp.write_text(text, encoding="utf-8")
        if self.path.exists():
            shutil.copy2(self.path, self.path.with_suffix(".bak.json"))
        os.replace(temp, self.path)
