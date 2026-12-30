"""项目内路径。运行数据默认放在项目旁边的 data 目录，可用 MJSACE_HOME 覆盖。"""

from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESOURCES = ROOT / "resources"
WEB = ROOT / "web"


def data_root() -> Path:
    raw = os.environ.get("MJSACE_HOME", "").strip()
    return Path(raw).expanduser() if raw else ROOT / "data"


def ensure_dirs() -> None:
    root = data_root()
    for name in ("logs", "runs", "captures", "maatoolkit", "quiz"):
        (root / name).mkdir(parents=True, exist_ok=True)
