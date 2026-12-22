import base64
import datetime as dt
import io
import json
import os
import unittest
from contextlib import redirect_stdout
from unittest.mock import Mock, patch

import instagram_private_replies as dm


REQUEST = dm.request
NOW = dm.instant("2026-12-21T12:10:00+03:00")
START = "2026-12-21T02:00:00+03:00"


def media(**kw):
    return {"id": "9001", "username": dm.HANDLE, "timestamp": "2026-12-21T09:00:00+0000",
            "media_product_type": "REELS", "caption": "Jupiter. Напишите «НАБОР» в комментариях.", **kw}


def comment(cid="200", who="103", **kw):
    return {"id": cid, "text": "набор", "from": {"id": who, "username": "reader" + who},
            "timestamp": "2026-12-21T09:05:01+0000", "hidden": False, **kw}


def state():
    return dm.Windows({"enabled": True, "active_from": START, "through": {}}, "first")


class Replies(unittest.TestCase):
    def setUp(self):
        self.ig = Mock(account="99")
        self.ig.media.return_value = [media()]
        self.ig.comments.return_value = [comment()]
        self.s = state()
        self.out = io.StringIO()
        p = patch.dict(os.environ, {"GH_TOKEN": "dummy", "IG_USER_ID": "99", "IG_ACCESS_TOKEN": "dummy"})
        p.start()
        self.addCleanup(p.stop)
        p = patch.object(dm, "request", return_value={"content": {"path": dm.STATE, "sha": "next"},
                                                     "commit": {"sha": "commit"}})
        self.api = p.start()
        self.addCleanup(p.stop)

    def poll(self, live=True, now=NOW):
        with redirect_stdout(self.out):
            dm.poll(self.ig, self.s, now, live)

    def test_keywords(self):
        for text in ["Расчёт", "  «РАСЧЕТ!» ", "расчёт 🙌", "👍расчёт", "расче\u0308т"]:
            self.assertEqual(dm.single_word(text), "РАСЧЕТ")
        for text in ["#набор", "расчёт или скидка", "набор123", "хочу набор", "не надо", "@НАБОР",
                     "на-бор", "HАБОР", "", None, 12, "https://t.me/набор"]:
            self.assertEqual(dm.single_word(text), "")

    def test_retired_words_cannot_trigger_even_on_old_posts(self):
        words = ("ЧЕХОЛ СКИДКА КОРОБ ЗАМЕР ЗАПАС КЛИК КИТАЙ ФОТО "
                 "ВЫПЛАТА ОБРАЗЕЦ РАЗМЕР ПОИСК").split()
        for word in words:
            self.assertNotIn(dm.fold(word), dm.templates())
            self.ig.media.return_value = [media(caption=f"Jupiter. Напишите «{word}» в комментариях.")]
            self.ig.comments.return_value = [comment(text=word)]
            self.poll()
        self.api.assert_not_called()
        self.ig.comments.assert_not_called()
        self.ig.send.assert_not_called()

    def test_no_new_sales_even_if_processing_enabled_and_old_caption_reused(self):
        for kind in ("REELS", "FEED"):
            for stamp in ("2026-12-21T21:00:00Z", "2026-12-23T12:00:00+03:00", None):
                item = media(media_product_type=kind, timestamp=stamp)
                self.assertEqual(dm.invitation_words(item, dm.templates()), {})
                self.ig.media.return_value = [item]
                self.poll(now=NOW + dt.timedelta(days=3))
        self.ig.comments.assert_not_called()
        self.ig.send.assert_not_called()
        self.api.assert_not_called()

    def test_paused_before_any_media_scan(self):
        self.s.value["enabled"] = False
        for live in (True, False):
            self.poll(live)
        self.ig.media.assert_not_called()
        self.api.assert_not_called()
        self.ig.send.assert_not_called()

    def test_caption_and_invitation_required(self):
        for caption in ("Набор от Jupiter", "Напишите «НАБОР» в комментариях", "Jupiter. Напишите в личку",
                        media()["caption"] * 2, "Jupiter. Напишите «ФОТО» в комментариях"):
            self.ig.media.return_value = [media(caption=caption)]
            self.poll()
        self.ig.media.return_value = [media(media_product_type="STORY")]
        self.poll()
        self.api.assert_not_called()
        self.ig.send.assert_not_called()

    def test_exclusions(self):
        self.ig.comments.return_value = [
            comment(text="сколько стоит набор?"), comment(text="ПАРТИЯ"), comment(hidden=True),
            comment(parent_id="201"), comment(who="99"), comment(**{"from":{"id":"888","username":dm.HANDLE.upper()}}),
            comment(timestamp=START), comment(timestamp="2026-12-18T10:00:00Z"),
            comment(timestamp=dm.iso(NOW)), comment(**{"from": {}}), comment(cid="bad"),
        ]
        self.poll()
        self.ig.send.assert_not_called()
        self.api.assert_not_called()

    def test_read_only_and_stop_switch(self):
        self.poll(False)
        self.s.value["enabled"] = False
        self.poll()
        self.ig.send.assert_not_called()
        self.api.assert_not_called()

    def test_claim_first_then_send_exactly_once(self):
        self.ig.comments.return_value = [comment(), comment(), comment("300"), comment("301", "110")]
        self.ig.send.side_effect = lambda *_: self.assertTrue(self.api.called)
        self.poll()
        self.ig.comments.return_value += [comment("410", timestamp="2026-12-21T09:11:05Z")]
        self.poll(now=NOW + dt.timedelta(minutes=3))
        self.assertEqual([x.args[0] for x in self.ig.send.call_args_list], ["200", "301"])
        self.assertEqual(self.api.call_count, 1)
        payload = self.api.call_args.args[-1]
        self.assertEqual(payload["sha"], "first")
        self.assertEqual(json.loads(base64.b64decode(payload["content"])), {
            "enabled":True, "active_from":START, "through":{"9001":"2026-12-21T09:09:57+00:00"}})
        for private in ("reader", "набор", "103", "200", "301"):
            self.assertNotIn(private, self.out.getvalue())

    def test_new_request_after_window(self):
        self.poll()
        self.api.return_value["content"]["sha"] = "next2"
        self.ig.comments.return_value.append(comment("201", "104", timestamp="2026-12-21T09:10:27Z"))
        self.poll(now=NOW + dt.timedelta(minutes=2))
        self.assertEqual(self.ig.send.call_count, 2)
        self.assertEqual(self.ig.send.call_args.args[0], "201")
        self.assertEqual(self.api.call_args.args[-1]["sha"], "next")

    def test_cas_conflict_or_missing_confirmation_never_sends(self):
        self.api.side_effect = [dm.Stop("conflict"), {}, dm.Stop("timeout")]
        for _ in range(3):
            with self.assertRaises(dm.Stop):
                self.poll()
        self.ig.send.assert_not_called()

    def test_uncertain_reply_never_retried(self):
        self.ig.send.side_effect = dm.Stop("Unconfirmed")
        with self.assertRaises(dm.Stop):
            self.poll()
        self.poll(now=NOW + dt.timedelta(minutes=1))
        self.ig.send.assert_called_once()

    def test_digest(self):
        self.ig.media.return_value = [media(media_product_type="FEED",
            caption="Дайджест Jupiter Agency · 21.12.2026\nНапишите «РАСЧЁТ» в комментариях.")]
        self.ig.comments.return_value = [comment(text="расчет!")]
        self.poll()
        self.ig.send.assert_called_once_with("200", dm.templates()["РАСЧЕТ"])

    def test_editorial_digest_does_not_trigger_replies_even_with_old_copy(self):
        for prefix in ("Дайджест Jupiter Agency · 22.12.2026", "Дайджест Jupiter Agency · 01.01.2027"):
            for suffix in ("", "\nНапишите «БЛОГЕР» в комментариях.",
                           "\nНапишите «БЛОГЕР» в комментариях.\nНапишите «КАБЕЛЬ» в комментариях."):
                self.ig.media.return_value = [media(media_product_type="FEED", caption=prefix+suffix)]
                self.ig.comments.return_value = [comment(text="БЛОГЕР")]
                self.poll()
        self.api.assert_not_called()
        self.ig.comments.assert_not_called()
        self.ig.send.assert_not_called()

    def test_old_caption_cannot_activate_new_digest(self):
        item = media(media_product_type="FEED", timestamp="2026-12-22T18:30:00Z",
                     caption="Дайджест Jupiter Agency · 21.12.2026\nНапишите «РАСЧЁТ» в комментариях.")
        self.assertFalse(dm.invitation_words(item, dm.templates()))

    def test_unknown_word_does_not_send_a_fallback(self):
        self.ig.media.return_value = [media(caption="За консультацией Jupiter напишите «ПОЛКА» в комментариях.")]
        self.ig.comments.return_value = [comment(text="полка!")]
        self.poll()
        self.ig.comments.assert_not_called()
        self.ig.send.assert_not_called()
        self.api.assert_not_called()

    def test_seven_days(self):
        self.poll(now=NOW + dt.timedelta(days=7))
        self.ig.send.assert_not_called()

    def test_instagram_post_contract(self):
        ig = dm.Instagram()
        self.api.return_value = {"message_id":"xyz", "recipient_id":"abc"}
        ig.send("200", "text")
        self.api.assert_called_once_with(dm.META, "dummy", "POST", f"/{ig.version}/99/messages",
                                         {"recipient":{"comment_id":"200"},"message":{"text":"text"}})
        self.api.return_value = {}
        with self.assertRaises(dm.Stop):
            ig.send("200", "text")

    def test_pagination_rebuilds_local_edge(self):
        ig = dm.Instagram()
        page = {"data":[comment()], "paging":{"next":"https://invalid.example", "cursors":{"after":"safe"}}}
        self.api.side_effect = [page, {"data":[comment("201","111")]}]
        rows = list(ig.comments(media(comments=page), dm.instant(START), dm.instant(START)))
        self.assertEqual(len(rows), 2)
        self.assertNotIn("invalid.example", str(self.api.call_args_list))
        self.assertIn("after=safe", self.api.call_args.args[-1])

    def test_historical_page_skips_no_longer_needed_calls(self):
        ig = dm.Instagram()
        page = {"data":[comment()], "paging":{"next":"next", "cursors":{"after":"safe"}}}
        rows = list(ig.comments(media(comments=page), dm.instant(START), NOW))
        self.assertEqual(rows, [])
        self.api.assert_not_called()

    def test_burst_never_sends_from_check_and_stops_on_pause(self):
        off = state()
        off.value["enabled"] = False
        with patch.object(dm, "utc_now", return_value=NOW), \
              patch.object(dm.Windows, "load", side_effect=[state(),state(),off]), \
              patch.object(dm.time, "sleep") as pause, patch.object(dm, "poll", return_value=NOW) as check:
            dm.run(False, "workflow_run")
            pause.assert_not_called()
            dm.run(True, "workflow_run")
            pause.assert_called_once_with(15)
            self.assertEqual(check.call_count, 2)

    def test_wakeup_gets_one_extra_read(self):
        with patch.object(dm.Windows, "load", return_value=state()), \
              patch.object(dm.time, "sleep") as pause, patch.object(dm, "poll", return_value=None) as check:
            dm.run(True, "schedule")
            pause.assert_not_called()
            dm.run(True, "workflow_dispatch")
            pause.assert_called_once_with(15)
            self.assertEqual(check.call_count, 3)

    def test_caption_from_owned_media(self):
        ig = dm.Instagram()
        self.api.return_value = {"data":[media(), media(timestamp="2026-12-19T13:00:00Z")]}
        self.assertEqual(list(ig.media(dm.instant(START))), [media()])
        self.assertIn("/99/media?", self.api.call_args.args[-1])

    def test_profile_mismatch_blocks(self):
        self.ig.media.return_value = [media(username="unrelated")]
        with self.assertRaises(dm.Stop):
            self.poll()
        self.api.assert_not_called()
        self.ig.send.assert_not_called()

    def test_interval_boundaries(self):
        self.assertEqual(dm.interval(None, NOW), 0)
        for seconds, interval in [(-1, 0), (0, 15), (599, 15), (600, 30),
                                  (1799, 30), (1800, 60), (3599, 60), (3600, 0)]:
            with self.subTest(age=seconds):
                self.assertEqual(dm.interval(NOW, NOW + dt.timedelta(seconds=seconds)), interval)

    def simulate(self, event):
        clock = [NOW]
        waits = []

        def advance(delay):
            self.assertGreater(delay, 0)
            waits.append(delay)
            clock[0] += dt.timedelta(seconds=delay)

        with patch.object(dm, "utc_now", side_effect=lambda: clock[0]), \
                patch.object(dm.time, "sleep", side_effect=advance), \
                patch.object(dm.Windows, "load", return_value=self.s) as load, \
                patch.object(dm, "Instagram", return_value=self.ig), redirect_stdout(self.out):
            dm.run(True, event)
        self.assertEqual(load.call_count, 1 + len(waits))
        return waits

    def test_first_hour_full_checks_and_one_reply(self):
        self.ig.media.return_value = [media(timestamp=dm.iso(NOW))]
        self.ig.comments.return_value = [
            comment(timestamp=dm.iso(NOW + dt.timedelta(seconds=2))),
            comment("250", timestamp=dm.iso(NOW + dt.timedelta(minutes=5)))
        ]
        self.ig.send.side_effect = lambda *_: self.assertEqual(self.ig.media.call_count, 2)
        waits = self.simulate("workflow_run")
        self.assertEqual(waits, [15] * 40 + [30] * 40 + [60] * 30)
        self.assertEqual(sum(waits), 3600)
        self.assertEqual(self.ig.media.call_count, 111)
        full = [c for c in self.ig.media.call_args_list if not c.kwargs["quick"]]
        self.assertEqual(len(full), 13)
        self.ig.send.assert_called_once_with("200", dm.templates()["НАБОР"])
        self.api.assert_called_once()

    def test_late_schedule_cannot_restart_the_hour(self):
        self.ig.comments.return_value = []
        self.ig.media.return_value = [media(timestamp=dm.iso(NOW - dt.timedelta(seconds=3590)))]
        self.assertEqual(self.simulate("schedule"), [10])
        self.ig.media.return_value = [media(timestamp=dm.iso(NOW - dt.timedelta(hours=2)))]
        self.assertEqual(self.simulate("schedule"), [])

    def test_publisher_before_media_is_visible(self):
        post = media(timestamp=dm.iso(NOW - dt.timedelta(seconds=3570)))
        self.ig.media.side_effect = [[], [post], [post]]
        self.assertEqual(self.simulate("workflow_run"), [15, 15])
        self.ig.send.assert_called_once()

    def test_quick_scan_covers_overlapping_posts(self):
        older = media(timestamp=dm.iso(NOW - dt.timedelta(seconds=3450)))
        later = media(id="9002", timestamp=dm.iso(NOW - dt.timedelta(seconds=3430)))
        self.ig.media.return_value = [later, older]
        self.ig.comments.return_value = []
        self.assertEqual(self.simulate("schedule"), [60, 60, 50])
        self.assertEqual(self.ig.comments.call_count, 8)
        self.assertTrue(self.ig.media.call_args_list[1].kwargs["quick"])

    def test_quick_scan_requests_smaller_page(self):
        ig = dm.Instagram()
        self.api.return_value = {"data": [media(), media(timestamp="2026-12-19T13:00:00Z")]}
        self.assertEqual(list(ig.media(dm.instant(START), quick=True)), [media()])
        self.assertIn("limit=4", self.api.call_args.args[-1])

    def test_nested_comments_do_not_require_cursor_for_edge_reload(self):
        ig = dm.Instagram()
        nested = {"data": [comment()], "paging": {"next": "https://invalid.example"}}
        self.api.return_value = {"data": [comment(), comment("201", "111")]}
        rows = list(ig.comments(media(comments=nested), dm.instant(START), dm.instant(START)))
        self.assertEqual(len(rows), 2)
        self.assertIn("/9001/comments?", self.api.call_args.args[-1])
        self.assertNotIn("invalid.example", str(self.api.call_args_list))

    def test_only_transient_reads_retry_once(self):
        with patch.object(dm.time, "sleep") as pause, patch.object(dm, "_request") as fetch:
            fetch.side_effect = [dm.TemporaryReadError("slow"), {"ok": True}]
            self.assertEqual(REQUEST(dm.META, "dummy", "GET", "/media"), {"ok": True})
            pause.assert_called_once_with(2)
            self.assertEqual(fetch.call_count, 2)
            for verb, error in [("GET", dm.Stop), ("PUT", dm.TemporaryReadError),
                                ("POST", dm.TemporaryReadError)]:
                fetch.reset_mock()
                fetch.side_effect = error("failed")
                with self.assertRaises(dm.Stop):
                    REQUEST(dm.META, "dummy", verb, "/edge")
                fetch.assert_called_once()
            pause.assert_called_once()


if __name__ == "__main__":
    unittest.main()
