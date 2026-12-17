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
            responses += [(0, {})] + [(200, {"status": "FINISHED"}), (200, {"data": []})] * 2
            with patch.object(th, "http", side_effect=responses) as requests:
                with self.assertRaises(RuntimeError):
                    self.send()
                self.send()
                self.assertEqual(self.log["one"]["status"], "pending")
                self.assertEqual(len(self.done), part)
                self.assertEqual(sum(r.args[0] == "POST" for r in requests.call_args_list), 2 * (part+1))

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

    def pending(self, part=0):
        self.log["one"] = {
            "publish_at": self.plan[0]["publish_at"], "part": part, "container_id": "c1",
            "media_ids": ["p1"] if part else [], "status": "pending", "updated_at": self.now.isoformat()
        }
        if part:
            self.done.append("one")
            self.log["one"]["published_at"] = (self.now - timedelta(seconds=30)).isoformat()

    def post(self, **kw):
        return dict({"id": "p1", "text": "x", "timestamp": self.now.isoformat(),
                     "media_type": "TEXT_POST", "owner": {"id": "uid"}}, **kw)

    def test_stale_finished_requires_two_reads_and_cannot_repost(self):
        self.pending()
        self.now += timedelta(days=3)
        with patch.object(th, "http", side_effect=[(200, {"status": "FINISHED"}),
                          (200, {"data": []}), (200, {"data": []})]) as api:
            th.deliver(self.plan, self.done, self.log, self.now, "uid", "unused", "example/test",
                       reconcile_only=True)
            self.send()
        self.assertEqual(self.log["one"]["status"], "closed_unconfirmed")
        self.assertEqual(self.log["one"]["container_id"], "c1")
        self.assertEqual(self.done, [])
        self.assertEqual([c.args[0] for c in api.call_args_list], ["GET"]*3)
        self.assertNotEqual(api.call_args_list[1].args[1], api.call_args_list[2].args[1])
        self.save.assert_called_once()

    def test_incomplete_or_conflicting_wide_check_cannot_close(self):
        self.pending()
        late = self.post(timestamp=(self.now+timedelta(minutes=30)).isoformat())
        self.now += timedelta(days=3)
        for outcome in [(200, {"data": [late]}), (200, {"data": [], "paging": {"next": "x"}}),
                        (200, {"data": [{}]}), (503, {})]:
            with patch.object(th, "http", side_effect=[(200, {"status": "FINISHED"}),
                              (200, {"data": []}), outcome]):
                self.send()
            self.assertEqual(self.log["one"]["status"], "pending")
            self.assertEqual(self.done, [])
            self.save.assert_not_called()

    def test_confirm_from_feed_after_timeout(self):
        self.plan[0]["replies"] = []
        def query(method, url, *args, **kwargs):
            if "/uid/threads?" in url:
                return 200, {"data": [self.post(timestamp=self.log["one"]["updated_at"])]}
            return 200, {"status": "PUBLISHED"}
        results = [(200, {"id": "c1"}), (200, {"status": "FINISHED"}), (0, {})]
        with patch.object(th, "http", side_effect=lambda *a, **k: results.pop(0) if results else query(*a, **k)) as api:
            self.send()
            self.send()
        self.assertEqual([x.args[0] for x in api.call_args_list], ["POST", "GET", "POST", "GET", "GET"])
        self.assertEqual(self.done, ["one"])
        self.assertEqual(self.log["one"]["status"], "sent")
        self.assertEqual(self.log["one"]["media_ids"], ["p1"])

    def test_recover_root_then_only_missing_reply(self):
        self.pending()
        self.now += timedelta(minutes=3)
        media = self.post(timestamp="2026-12-14T06:05:03+0000")
        with patch.object(th, "http", side_effect=[(200, {"status": "PUBLISHED"}), (200, {"data": [media]}),
                (200, {"id": "c2"}), (200, {"status": "FINISHED"}), (200, {"id": "p2"})]) as api:
            self.send()
        self.assertEqual(self.done, ["one"])
        self.assertEqual(self.log["one"]["media_ids"], ["p1","p2"])
        self.assertEqual(self.log["one"]["published_at"], "2026-12-14T09:05:03+03:00")
        self.assertEqual(api.call_args_list[2].args[2]["reply_to_id"], "p1")

    def test_reply_must_belong_to_parent(self):
        self.pending(1)
        reply = self.post(id="p2", text="y", replied_to={"id": "wrong"})
        for parent, status in [("wrong", "pending"), ("p1", "sent")]:
            reply["replied_to"]["id"] = parent
            with patch.object(th, "http", side_effect=[(200, {"status":"PUBLISHED"}),
                                                       (200, {"data":[reply]})]) as api:
                self.send()
                self.assertIn("/uid/replies?", api.call_args_list[1].args[1])
                self.assertTrue(all(c.args[0]=="GET" for c in api.call_args_list))
                self.assertEqual(self.log["one"]["status"], status)
        self.assertEqual(self.done, ["one"])
        self.assertEqual(self.log["one"]["media_ids"], ["p1", "p2"])

    def test_no_inference_from_missing_or_ambiguous_evidence(self):
        self.pending()
        for state, feed in [
            ("PUBLISHED", {"data":[]}),
            ("FINISHED", {"data":[]}),
            ("ERROR", {"data":[self.post()]}),
            ("EXPIRED", {"error":{"message":"oops"}}),
            ("PUBLISHED", {"data":[self.post(), self.post(id="p2")]}),
            ("PUBLISHED", {"data":[self.post()], "paging":{"next":"ignored"}}),
            ("PUBLISHED", {"data":[self.post(timestamp="2026-12-13T06:04:59Z")]}),
            ("PUBLISHED", {"data":[self.post(text="xx")]}),
            ("PUBLISHED", {"data":[self.post(owner={"id":"other"})]}),
            ("PUBLISHED", {"data":[self.post(media_type="IMAGE")]}),
            ("PUBLISHED", {"data":[self.post(timestamp=None)]}),
        ]:
            with patch.object(th, "http", side_effect=[(200, {"status":state}), (200, feed)]) as api:
                self.send()
                self.assertTrue(all(c.args[0]=="GET" for c in api.call_args_list))
                self.assertEqual(self.log["one"]["status"], "pending")
                self.assertEqual(self.done, [])
                self.save.assert_not_called()

    def test_confirmed_terminal_failure_is_not_sent(self):
        for part, status in [(0, "skipped"), (1, "partial")]:
            self.pending(part)
            with patch.object(th, "http", side_effect=[(200, {"status":"EXPIRED"}), (200, {"data":[]})]) as api:
                self.send()
                self.send()
                self.assertTrue(all(c.args[0]=="GET" for c in api.call_args_list))
                self.assertEqual(self.log["one"]["status"], status)
                self.assertEqual(len(self.done), part)

    def test_reconciliation_mode_cannot_send(self):
        self.pending()
        self.plan.append({"id":"two","publish_at":"2026-12-14 09:02","text":"z"})
        with patch.object(th,"http",side_effect=[(200, {"status":"PUBLISHED"}), (200, {"data":[self.post()]})]) as api:
            th.deliver(self.plan, self.done, self.log, self.now, "uid","unused","example/test",reconcile_only=True)
        self.assertTrue(all(c.args[0]=="GET" for c in api.call_args_list))
        self.assertEqual(self.log["one"]["status"],"replies_due")
        self.assertNotIn("two", self.log)
        self.assertEqual(self.done, ["one"])

    def test_pending_does_not_block_independent_slot(self):
        self.pending()
        self.now += timedelta(hours=3)
        self.plan.append({"id":"two","publish_at":"2026-12-14 12:00","text":"z"})
        with patch.object(th,"http",side_effect=[(0, {}), (503, {}), (200, {"id":"c2"}),
                                                  (200, {"status":"FINISHED"}), (200, {"id":"p2"})]):
            self.send()
        self.assertEqual(self.log["one"]["status"],"pending")
        self.assertEqual(self.done, ["two"])

    def test_changed_draft_cannot_be_confirmed(self):
        self.pending()
        self.log["one"]["fingerprint"] = th.fingerprint(self.plan[0])
        self.plan[0]["text"] = "changed"
        with patch.object(th,"http") as api:
            self.send()
            api.assert_not_called()
        self.assertEqual(self.log["one"]["status"],"pending")
