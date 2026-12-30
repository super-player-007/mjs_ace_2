from __future__ import annotations

import io
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from PIL import Image

from mjsace.profiles import ProfileStore
from mjsace.session import Session


class SessionTests(unittest.TestCase):
    def test_queue_requires_device(self):
        old = os.environ.get("MJSACE_HOME")
        with tempfile.TemporaryDirectory() as directory:
            os.environ["MJSACE_HOME"] = directory
            try:
                session = Session(store=ProfileStore(Path(directory) / "profiles.json"))
                ok, errors = session.start_queue([{"task_id": "screenshot", "values": {}}])
                self.assertFalse(ok)
                self.assertIn("设备还没有连接", errors[0])
            finally:
                if old is None:
                    os.environ.pop("MJSACE_HOME", None)
                else:
                    os.environ["MJSACE_HOME"] = old

    def test_preview_uses_cached_image_while_running(self):
        old = os.environ.get("MJSACE_HOME")
        with tempfile.TemporaryDirectory() as directory:
            os.environ["MJSACE_HOME"] = directory
            try:
                session = Session(store=ProfileStore(Path(directory) / "profiles.json"))
                image = np.zeros((720, 1280, 3), dtype=np.uint8)
                session.controller = SimpleNamespace(cached_image=image)
                session.connected = True
                session.running = True
                with patch.object(session, "_screencap") as screencap:
                    result = session._preview_image()
                self.assertIs(result, image)
                screencap.assert_not_called()
            finally:
                if old is None:
                    os.environ.pop("MJSACE_HOME", None)
                else:
                    os.environ["MJSACE_HOME"] = old

    def test_idle_preview_takes_fresh_screenshot(self):
        old = os.environ.get("MJSACE_HOME")
        with tempfile.TemporaryDirectory() as directory:
            os.environ["MJSACE_HOME"] = directory
            try:
                session = Session(store=ProfileStore(Path(directory) / "profiles.json"))
                image = np.zeros((720, 1280, 3), dtype=np.uint8)
                session.controller = SimpleNamespace()
                session.connected = True
                session.running = False
                with patch.object(session, "_screencap", return_value=image) as screencap:
                    result = session._preview_image()
                self.assertIs(result, image)
                screencap.assert_called_once()
            finally:
                if old is None:
                    os.environ.pop("MJSACE_HOME", None)
                else:
                    os.environ["MJSACE_HOME"] = old

    def test_preview_jpeg_is_downscaled(self):
        image = np.zeros((720, 1280, 3), dtype=np.uint8)
        data = Session._preview_encode_jpeg(image)
        self.assertTrue(data.startswith(b"\xff\xd8"))
        with Image.open(io.BytesIO(data)) as jpeg:
            self.assertEqual(jpeg.size, (640, 360))

    def test_unready_task_is_rejected(self):
        old = os.environ.get("MJSACE_HOME")
        with tempfile.TemporaryDirectory() as directory:
            os.environ["MJSACE_HOME"] = directory
            try:
                session = Session(store=ProfileStore(Path(directory) / "profiles.json"))
                from dataclasses import replace
                from mjsace.tasks import GUILD_RUSH

                with patch(
                    "mjsace.session.get_task",
                    return_value=replace(GUILD_RUSH, ready=False),
                ):
                    ok, errors = session.start_queue(
                        [{"task_id": "guild_rush", "values": {"attack_count": 1}}]
                    )
                self.assertFalse(ok)
                self.assertTrue(any("接入中" in message for message in errors))
            finally:
                if old is None:
                    os.environ.pop("MJSACE_HOME", None)
                else:
                    os.environ["MJSACE_HOME"] = old


if __name__ == "__main__":
    unittest.main()
