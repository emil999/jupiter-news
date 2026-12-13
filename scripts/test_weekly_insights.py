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
