import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import reels_insights as ri


class WeeklyInsightsTest(unittest.TestCase):
    def test_partial_and_complete(self):
        day = datetime(2026, 12, 14, 12, tzinfo=timezone.utc)
        now = day + timedelta(weeks=2)
        pubs, snaps = {}, {}
        for n in range(7):
            stamp = day + timedelta(days=n)
            pubs[str(n)] = dict(publish_on=stamp.date().isoformat(), published_at=stamp.isoformat(),
                                series=ri.series_for(stamp.date()), media_id=str(n))
            snaps[str(n)] = dict(media_id=str(n), values={"reach": 19999, "ig_reels_avg_watch_time": 4021, "saved": 15, "shares": 3})
        with tempfile.TemporaryDirectory() as root, patch.object(ri, "WEEKLY", Path(root)/"report.json"):
            ri.weekly_review(now, pubs, snaps, {})
            result = json.loads(ri.WEEKLY.read_text())
            self.assertEqual(result["status"], "complete")
            self.assertEqual(result["week_start"], "2026-12-14")
            self.assertNotIn("19999", ri.WEEKLY.read_text())
            self.assertNotIn("4021", ri.WEEKLY.read_text())
            snaps["1"]["media_id"] = "old"
            ri.weekly_review(now, pubs, snaps, {})
            self.assertEqual(json.loads(ri.WEEKLY.read_text())["status"], "partial")


class DurationTrialTest(unittest.TestCase):
    def setUp(self):
        self.pubs, self.snaps = {}, {}
        for n, (day, length) in enumerate(ri.TRIAL.items()):
            published = datetime.fromisoformat(day + "T12:05:00+03:00")
            self.pubs[str(n)] = dict(publish_on=day, published_at=published.isoformat(),
                                     series=ri.series_for(published.date()), duration=length, media_id=str(n))
            self.snaps[str(n)] = dict(media_id=str(n), observed_at=(published+timedelta(days=7)).isoformat(),
                                      values={"ig_reels_avg_watch_time": 8123 if length == 55 else 5011,
                                              "reach": 13579, "saved": 6 if length == 55 else 10, "shares": 3})

    def test_trial_medians_tie_and_privacy(self):
        result = ri.duration_review(self.pubs, self.snaps)
        self.assertEqual(result["status"], "complete")
        self.assertEqual(result["published"], {"30": 7, "55": 7})
        self.assertEqual(result["metrics"]["avg_watch_time"]["leaders"], ["55"])
        self.assertEqual(result["metrics"]["saves_per_1000_reached"]["leaders"], ["30"])
        self.assertCountEqual(result["metrics"]["shares_per_1000_reached"]["leaders"], ["30", "55"])
        self.assertNotIn("8123", json.dumps(result))
        self.assertNotIn("13579", json.dumps(result))

    def test_zero_reach_wrong_media_and_late_measurement(self):
        self.snaps["1"]["values"]["reach"] = 0
        result = ri.duration_review(self.pubs, self.snaps)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["metrics"]["saves_per_1000_reached"]["leaders"], [])
        self.snaps["0"]["media_id"] = "previous"
        self.snaps["2"]["observed_at"] = (ri.timestamp(self.pubs["2"]["published_at"]) + timedelta(days=8)).isoformat()
        result = ri.duration_review(self.pubs, self.snaps)
        self.assertEqual(result["metrics"]["avg_watch_time"]["coverage"]["55"], 5)
        self.assertEqual(result["metrics"]["avg_watch_time"]["leaders"], [])

    def test_wrong_duration_shifted_and_duplicate_release(self):
        self.pubs["0"]["duration"] = 30
        self.pubs["2"]["published_at"] = "2026-12-22T21:15:00Z"
        self.pubs["extra"] = dict(self.pubs["4"])
        result = ri.duration_review(self.pubs, self.snaps)
        self.assertEqual(result["published"], {"55": 4, "30": 7})
        self.assertTrue(all(not r["leaders"] for r in result["metrics"].values()))

    def test_weekly_report_waits_for_observation_window(self):
        with tempfile.TemporaryDirectory() as root, patch.object(ri, "WEEKLY", Path(root)/"report.json"):
            for day in [9, 10]:
                ri.weekly_review(datetime(2027, 1, day, 2, tzinfo=timezone.utc), self.pubs, self.snaps, {})
                result = json.loads(ri.WEEKLY.read_text())
                self.assertEqual("duration_trial" in result, day == 10)
            self.assertEqual(result["duration_trial"]["status"], "complete")
