from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from mjsace.profiles import ProfileStore, default_store, normalize_profile


class ProfileTests(unittest.TestCase):
    def test_default_profile_has_all_tasks(self):
        store = default_store()
        profile = store["profiles"][0]
        self.assertEqual(len(profile["tasks"]), 8)
        self.assertTrue(all(not item["enabled"] for item in profile["tasks"]))

    def test_normalize_adds_missing_tasks(self):
        profile, errors = normalize_profile({"id": "p1", "name": "测试", "tasks": []})
        self.assertEqual(errors, [])
        self.assertEqual(len(profile["tasks"]), 8)

    def test_unknown_task_is_reported(self):
        _, errors = normalize_profile({"tasks": [{"task_id": "nope", "values": {}}]})
        self.assertTrue(any("未知任务" in message for message in errors))

    def test_store_round_trip_and_backup(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "profiles.json"
            store = ProfileStore(path)
            data = store.load()
            self.assertEqual(data["active"], "default")
            data = store.create("第二套")
            self.assertEqual(len(data["profiles"]), 2)
            profile = data["profiles"][-1]
            profile["name"] = "改名"
            saved, errors = store.upsert(profile)
            self.assertEqual(errors, [])
            self.assertEqual(saved["active"], profile["id"])
            loaded = ProfileStore(path).load()
            names = {item["id"]: item["name"] for item in loaded["profiles"]}
            self.assertEqual(names[profile["id"]], "改名")
            self.assertTrue(path.with_suffix(".bak.json").exists())

    def test_bad_value_does_not_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "profiles.json"
            store = ProfileStore(path)
            store.load()
            before = json.loads(path.read_text(encoding="utf-8"))
            profile = json.loads(json.dumps(before["profiles"][0], ensure_ascii=False))
            profile["tasks"][0]["values"]["bogus"] = 1
            _, errors = store.upsert(profile)
            self.assertTrue(errors)
            after = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
