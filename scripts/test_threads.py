import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

import threads_publish as th


class DeliveryTest(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 14, 9, 5, tzinfo=th.MSK)
        self.plan = [dict(id="one", publish_at="2026-12-14 09:00", text="x", replies=["y"])]
        self.done, self.log = [], {}
        checkpoint = patch.object(th, "checkpoint")
        self.save = checkpoint.start()
        self.addCleanup(checkpoint.stop)
        sleep = patch.object(th.time, "sleep")
        sleep.start()
        self.addCleanup(sleep.stop)

    def send(self):
        th.deliver(self.plan, self.done, self.log, self.now, "uid", "unused", "example/test")

    def test_expired_is_not_sent(self):
        self.now += timedelta(hours=3)
        self.send()
        self.assertEqual(self.done, [])
        self.assertEqual(self.log["one"]["status"], "skipped")

    def test_no_blind_retry(self):
        for part in (0, 1):
            self.log.clear()
            self.done.clear()
            responses = [(200, {"id": "c1"}), (200, {"status": "FINISHED"})]
            if part:
                responses += [(200, {"id": "p1"}), (200, {"id": "c2"}), (200, {"status": "FINISHED"})]
            responses += [(0, {})]
            with patch.object(th, "http", side_effect=responses):
                with self.assertRaises(RuntimeError):
                    self.send()
                self.send()
                self.assertEqual(self.log["one"]["status"], "pending")
                self.assertEqual(len(self.done), part)

    def test_reply_only_after_container_failure(self):
        with patch.object(th, "http", side_effect=[(200, {"id": "c1"}), (200, {"status": "FINISHED"}),
                (200, {"id": "p1"}), (400, {})]):
            with self.assertRaises(RuntimeError):
                self.send()
        self.assertEqual(self.log["one"]["status"], "replies_due")
        with patch.object(th, "http", side_effect=[(200, {"id": "c2"}), (200, {"status": "FINISHED"}),
                (200, {"id": "p2"})]) as call:
            self.send()
            self.send()
            self.assertEqual(call.call_args_list[0].args[2]["reply_to_id"], "p1")
        self.assertEqual(self.done, ["one"])
        self.assertEqual(self.log["one"]["media_ids"], ["p1", "p2"])
        self.assertEqual(self.log["one"]["status"], "sent")

    def test_reservation_must_be_confirmed_first(self):
        self.save.side_effect = OSError("git push failed")
        with patch.object(th, "http", side_effect=[(200, {"id": "c1"}), (200, {"status": "FINISHED"})]):
            with self.assertRaises(OSError):
                self.send()
