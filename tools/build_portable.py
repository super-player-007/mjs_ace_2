"""Build a self-contained Windows folder and zip for mjs_ace_2.

The bundle contains the local Python runtime, the project's installed
site-packages, the application, templates, OCR models and the user data
needed to start the console without a system Python installation.

Run with the project's virtual environment:
    .venv\\Scripts\\python.exe tools\\build_portable.py
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
PACKAGE = DIST / "mjs_ace_2_portable"
BASE_PYTHON = Path(sys.base_prefix)
VENV_SITE = ROOT / ".venv" / "Lib" / "site-packages"
VERSION = "0.3.0"


def _ignore_base(directory: str, names: list[str]) -> set[str]:
    path = Path(directory)
    if path == BASE_PYTHON:
        return {name for name in names if name in {"Doc", "include", "libs", "Scripts", "tcl", "share"}}
    if path == BASE_PYTHON / "Lib":
        return {
            name
            for name in names
            if name in {"site-packages", "test", "idlelib", "tkinter", "turtledemo", "ensurepip", "venv", "lib2to3"}
        }
    return set()


def _copy_project() -> None:
    for name in ("mjsace", "resources", "web", "docs", "tests", "tools"):
        source = ROOT / name
        if source.exists():
            shutil.copytree(source, PACKAGE / name, dirs_exist_ok=True)
    for name in ("README.md", "pyproject.toml", "requirements.txt"):
        source = ROOT / name
        if source.exists():
            shutil.copy2(source, PACKAGE / name)
    data_target = PACKAGE / "data"
    data_target.mkdir(parents=True, exist_ok=True)
    for item in (ROOT / "data").iterdir():
        if item.name in {"captures", "runs", "logs"}:
            continue
        if item.is_dir():
            shutil.copytree(item, data_target / item.name, dirs_exist_ok=True)
        else:
            shutil.copy2(item, data_target / item.name)


def build() -> Path:
    if not BASE_PYTHON.is_dir():
        raise SystemExit(f"找不到 Python 基础目录：{BASE_PYTHON}")
    if not VENV_SITE.is_dir():
        raise SystemExit(f"找不到虚拟环境依赖目录：{VENV_SITE}")
    if PACKAGE.exists():
        shutil.rmtree(PACKAGE)
    PACKAGE.mkdir(parents=True)

    shutil.copytree(BASE_PYTHON, PACKAGE / "runtime" / "python", ignore=_ignore_base)
    shutil.copytree(VENV_SITE, PACKAGE / "runtime" / "site-packages", dirs_exist_ok=True)
    _copy_project()

    launcher = (
        "@echo off\n"
        "chcp 65001 >nul\n"
        "cd /d \"%~dp0\"\n"
        "set \"PYTHONHOME=%~dp0runtime\\python\"\n"
        "set \"PYTHONPATH=%~dp0runtime\\site-packages;%~dp0\"\n"
        "set \"MJSACE_HOME=%~dp0data\"\n"
        "\"%~dp0runtime\\python\\python.exe\" -m mjsace %*\n"
        "if errorlevel 1 pause\n"
    )
    (PACKAGE / "启动-便携版.bat").write_text(launcher, encoding="utf-8")
    (PACKAGE / "README-便携版.txt").write_text(
        "名将杀助手便携版 %s\n\n"
        "1. 解压整个文件夹到任意目录。\n"
        "2. 双击 启动-便携版.bat。\n"
        "3. 控制台会自动打开；按 README.md 配置设备并运行任务。\n\n"
        "目录说明：\n"
        "- runtime/python：自带 Python 运行时\n"
        "- runtime/site-packages：MaaFramework、OCR 依赖等\n"
        "- data：方案、题库和游戏数据（不含历史截图/日志）\n"
        "- 游戏模拟器仍需另行安装，并通过 adb 连接。\n" % VERSION,
        encoding="utf-8",
    )

    archive = shutil.make_archive(
        str(DIST / f"mjs_ace_2_portable_{VERSION}"),
        "zip",
        root_dir=DIST,
        base_dir=PACKAGE.name,
    )
    return Path(archive)


if __name__ == "__main__":
    print(build())
