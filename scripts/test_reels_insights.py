"""Offline tests for dropped Reels and failed Instagram requests."""
import io
import json
import os
import tempfile
import unittest
import urllib.error
from contextlib import redirect_stdout
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import reels_insights as ri


def rejected(code=100, subcode=33, status=400):
    detail = {"code": code, "error_subcode": subcode, "message": "sensitive response text"}
    body = io.BytesIO(json.dumps({"error": detail}).encode())
    return urllib.error.HTTPError("https://example.invalid", status, "", {}, body)


class ObservationTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.now = datetime(2026, 12, 19, 21, 13, tzinfo=ri.UTC)
        self.pubs = {}
        for key, ident, slot, hours in (("first", "11", "11", 175), ("second", "22", "12", 174),
                                        ("recent", "33", "19", 11)):
            self.pubs[key] = {"media_id": ident, "publish_on": "2026-12-" + slot,
                              "series": "card", "published_at": (self.now - timedelta(hours=hours)).isoformat(),
                              "permalink": f"https://www.instagram.com/reel/{key}/"}
        self.recent = {"id": "33", "media_product_type": "REELS", "permalink": self.pubs["recent"]["permalink"],
                       "timestamp": self.pubs["recent"]["published_at"]}
        self.page = {"data": [self.recent]}
        self.path = root / "reels-pilot-snapshots.json"
        self.requests = []
        self.responses = {}
        self.stdout = io.StringIO()
        self.enterContext(redirect_stdout(self.stdout))
        self.enterContext(patch.multiple(ri, PUBLICATIONS=root / "releases.json", WEEKLY=root / "weekly.json",
                                         REVIEW=root / "pilot.json"))
        ri.PUBLICATIONS.write_text(json.dumps(self.pubs))
        self.enterContext(patch.dict(os.environ, {"GITHUB_EVENT_NAME": "schedule", "RUNNER_TEMP": tmp.name,
                                                 "IG_ACCESS_TOKEN": "private-token", "IG_USER_ID": "77",
                                                 "REELS_PILOT_INSIGHTS": ""}))
        self.enterContext(patch.object(ri, "graph_get", side_effect=self.request))

    def request(self, path, params, token):
        self.requests.append(path)
        if path in self.responses:
            raise self.responses[path]()
        if path == "77/media":
            return self.page
        if "/" not in path:
            return {"id": path}
        return {"data": [{"name": params["metric"], "values": [{"value": 72193}]}]}

    def missing(self, ident):
        self.responses[ident] = self.responses[ident + "/insights"] = rejected

    def test_isolated_unavailable_not_zero_and_recovers_in_window(self):
        self.missing("11")
        self.assertEqual(ri.run(self.now), 0)
        state = json.loads(self.path.read_text())
        self.assertEqual(state["issues"], {"first": ["media_unavailable"]})
        self.assertEqual(set(state["snapshots"]), {"second"})
        self.assertEqual(len(state["snapshots"]["second"]["values"]), 4)
        self.assertEqual(self.requests.count("11/insights"), 1)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertIn("first", self.stdout.getvalue())
        for secret in ("72193", "private-token", "sensitive response"):
            self.assertNotIn(secret, self.stdout.getvalue())
        os.environ["REELS_PILOT_INSIGHTS"] = self.path.read_text()
        self.requests.clear()
        self.responses.clear()
        self.assertEqual(ri.run(self.now + timedelta(hours=1)), 0)
        self.assertNotIn("22/insights", self.requests)
        restored = json.loads(self.path.read_text())
        self.assertEqual(restored["issues"], {})
        self.assertEqual(set(restored["snapshots"]), {"first", "second"})

    def test_two_missing_share_one_control_and_stay_out_of_rankings(self):
        self.missing("11")
        self.missing("22")
        self.assertEqual(ri.run(self.now), 0)
        self.assertEqual(self.requests.count("77/media"), 1)
        self.assertEqual(self.requests.count("33/insights"), 4)
        state = json.loads(self.path.read_text())
        self.assertFalse(state["snapshots"])
        self.assertEqual(set(state["issues"]), {"first", "second"})
        result = ri.review(self.pubs, state["snapshots"], state["issues"])
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["missing_data_reasons"], ["media_unavailable"])
        self.assertTrue(all(not sum(v["coverage"].values()) for v in result["metrics"].values()))

    def test_push_checks_due_media_without_writing(self):
        os.environ["GITHUB_EVENT_NAME"] = "push"
        self.missing("11")
        self.assertEqual(ri.run(self.now), 0)
        self.assertIn("11/insights", self.requests)
        self.assertIn("22/insights", self.requests)
        self.assertFalse(any(f.exists() for f in (self.path, ri.WEEKLY, ri.REVIEW)))

    def test_generic_100_must_not_be_downgraded(self):
        self.responses["11/insights"] = lambda: rejected(subcode=None)
        self.assertEqual(ri.run(self.now), 1)
        self.assertNotIn("11", self.requests)
        self.assertNotIn("media_unavailable", self.path.read_text())
        self.responses["11/insights"] = rejected
        self.responses["11"] = lambda: rejected(subcode=None)
        self.assertEqual(ri.run(self.now), 1)
        self.assertIn("11", self.requests)
        self.assertNotIn("media_unavailable", self.path.read_text())

    def test_readable_media_with_rejected_insights_is_an_error(self):
        self.responses["11/insights"] = rejected
        self.assertEqual(ri.run(self.now), 1)
        self.assertNotIn("media_unavailable", self.path.read_text())

    def test_timeline_follows_only_the_cursor_and_checks_next_page(self):
        pages = [{"data": [self.recent], "paging": {"next": "untrusted", "cursors": {"after": "next"}}},
                 {"data": [dict(self.recent, id="11")]}]
        with patch.object(ri, "graph_get", side_effect=pages) as get:
            media = ri.account_media("77", "token", self.now - timedelta(days=8))
        self.assertEqual(set(media), {"11", "33"})
        self.assertEqual(get.call_args.args[0], "77/media")
        self.assertEqual(get.call_args.args[1]["after"], "next")

    def test_missing_permissions_rate_limit_and_timeout_do_not_pass(self):
        for failure in (lambda: rejected(190), lambda: rejected(10), lambda: rejected(4, status=429), TimeoutError):
            with self.subTest(failure=failure):
                self.responses["11/insights"] = failure
                self.assertEqual(ri.run(self.now), 1)
                self.assertNotIn("media_unavailable", self.path.read_text())
        self.assertNotIn("77/media", self.requests)

    def test_conflicting_account_or_failed_control_is_an_error(self):
        self.missing("11")
        extra = dict(self.recent, id="11")
        other = dict(self.recent, id="44", permalink=self.pubs["first"]["permalink"])
        for page in ({"data": [self.recent, extra]}, {"data": [self.recent, other]}, {"data": []},
                     {"data": [self.recent], "paging": {"next": "untrusted"}}):
            with self.subTest(page=page):
                self.page = page
                self.assertEqual(ri.run(self.now), 1)
                self.assertNotIn("media_unavailable", self.path.read_text())
        self.page = {"data": [self.recent]}
        self.responses["33/insights"] = lambda: rejected(190)
        self.assertEqual(ri.run(self.now), 1)

    def test_window_is_based_on_actual_release(self):
        pub = self.pubs["first"]
        start = ri.timestamp(pub["published_at"])
        for minutes, ok in [(167*60+59, False), (168*60, True), (192*60-1, True), (192*60, False)]:
            self.assertEqual(ri.due(pub, start + timedelta(minutes=minutes)), ok)
