"""导入旧项目里的用户数据，不复制旧程序的代码和图片。

用法：
    python tools/import_legacy.py --legacy-root D:\\mjs

会读取（存在才导入）：
* agent/answer.json      -> data/quiz/answers.json
* agent/赠礼记录.txt     -> data/gift_pairs.json
* agent/所有武将列表.txt -> data/general_roster.json

导入后的文件是新版自己的格式，运行时仍只读取 data/ 下的文件。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def import_quiz(source: Path, target: Path) -> int:
    raw = json.loads(source.read_text(encoding="utf-8"))
    items = raw.get("entries") if isinstance(raw, dict) else raw
    if not isinstance(items, list):
        raise ValueError("旧题库格式无法识别")
    entries = []
    for item in items:
        if not isinstance(item, dict):
            continue
        question = str(item.get("q") or item.get("question") or "").strip()
        answer = str(item.get("a") or item.get("answer") or "").strip()
        keys = item.get("keys") or []
        if question and answer:
            entries.append({"q": question, "a": answer, "keys": [str(key) for key in keys]})
    payload = {
        "version": 1,
        "source": f"由本地文件导入：{source.name}",
        "count": len(entries),
        "entries": entries,
    }
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return len(entries)


def import_gift_pairs(source: Path, target: Path) -> int:
    pairs: dict[str, str] = {}
    pattern = re.compile(r"^\s*(.+?)\s*:\s*(.+?)\s*;?\s*$")
    for line in source.read_text(encoding="utf-8").splitlines():
        match = pattern.match(line)
        if match:
            name = match.group(1).strip()
            style = match.group(2).strip()
            if name and style:
                pairs[name] = style
    payload = {"version": 1, "source": f"由本地文件导入：{source.name}", "pairs": pairs}
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return len(pairs)


def import_roster(source: Path, target: Path) -> int:
    names: list[str] = []
    for line in source.read_text(encoding="utf-8-sig").splitlines():
        for part in re.split(r"[,，、\s]+", line):
            name = part.strip()
            if name and name not in names:
                names.append(name)
    payload = {"version": 1, "source": f"由本地文件导入：{source.name}", "names": names}
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return len(names)


def main() -> int:
    parser = argparse.ArgumentParser(description="导入旧项目里的用户数据")
    parser.add_argument("--legacy-root", default=r"D:\mjs", help="旧项目根目录")
    parser.add_argument("--data-root", default=str(ROOT / "data"), help="新版数据目录")
    args = parser.parse_args()
    legacy = Path(args.legacy_root)
    data = Path(args.data_root)
    result: dict[str, int] = {}

    quiz_source = legacy / "agent" / "answer.json"
    if quiz_source.is_file():
        result["题库条目"] = import_quiz(quiz_source, data / "quiz" / "answers.json")
    gift_source = legacy / "agent" / "赠礼记录.txt"
    if gift_source.is_file():
        result["赠礼名/字对照"] = import_gift_pairs(gift_source, data / "gift_pairs.json")
    roster_source = legacy / "agent" / "所有武将列表.txt"
    if roster_source.is_file():
        result["武将名单"] = import_roster(roster_source, data / "general_roster.json")

    if not result:
        print("没有找到可导入的数据文件。")
        return 1
    for label, count in result.items():
        print(f"已导入 {label}：{count}")
    print(f"数据目录：{data}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
