import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import instagram_reel as reel


class AssetsTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for key, value in [("APPROVED", self.root / "approved.json"), ("VIDEO_DIR", self.root)]:
            obj = patch.object(reel, key, value)
            obj.start()
            self.addCleanup(obj.stop)
        self.script = dict(id="sample", caption="old", publish_on="2026-12-20", voiceover=[{"text": "Речь"}]*6)
        self.video = self.root / "sample.mp4"
        self.video.write_bytes(b"approved")
        reel.write_json(reel.APPROVED, {"sample": {
            "publish_on": "2026-12-20", "reviewed_lines": 6,
            "script_sha256": reel.script_digest(self.script), "sha256": reel.digest(b"approved")}})

    def test_changed_script_and_video_block_container(self):
        with patch.object(reel, "graph") as graph:
            for changed in [dict(self.script, caption="new"), dict(self.script, id="../sample")]:
                with self.assertRaises(ValueError):
                    reel.prepare(changed, None, "uid", "unused")
            self.video.write_bytes(b"changed")
            with self.assertRaises(ValueError):
                reel.approved_file(self.script)
            graph.assert_not_called()

    def test_verify_remote_bytes(self):
        with patch.object(reel, "check_upload"), patch.object(reel.subprocess, "check_output", return_value="abc"):
            with patch.object(reel, "http", return_value=(200, b"wrong")):
                with self.assertRaises(RuntimeError):
                    reel.approved_url(self.script)
            with patch.object(reel, "http", return_value=(200, b"approved")):
                url, checksum = reel.approved_url(self.script)
                self.assertIn("/abc/", url)
                self.assertEqual(checksum, reel.digest(b"approved"))

    def test_missing_approval_or_file(self):
        reel.write_json(reel.APPROVED, {})
        with self.assertRaises(ValueError):
            reel.approved_file(self.script)
        self.video.unlink()
        with self.assertRaises(ValueError):
            reel.approved_file(self.script)
