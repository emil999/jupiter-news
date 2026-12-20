import base64
import datetime as dt
import io
import json
import os
import unittest
from contextlib import redirect_stdout
from unittest.mock import Mock, patch

import instagram_private_replies as dm


NOW = dm.instant("2026-12-21T12:10:00+03:00")
START = "2026-12-21T02:00:00+03:00"


def media(**kw):
    return {"id": "9001", "username": "agency", "timestamp": "2026-12-21T09:00:00+0000",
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

    def test_all_current_words(self):
        texts = dm.templates()
        words = ("НАБОР ПАРТИЯ ЧЕХОЛ СКИДКА КОРОБ ЗАМЕР ЗАПАС КЛИК СУМКА ФОТО ВЫПЛАТА "
                 "ОБРАЗЕЦ РАЗМЕР ПОИСК КИТАЙ РАСЧЁТ РАЗБОР").split()
        for w in words:
            self.assertIn(dm.fold(w), texts)
            self.assertIn("?", texts[dm.fold(w)])
        self.assertEqual(len({texts[dm.fold(w)] for w in words}), len(words))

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
            comment(parent_id="201"), comment(who="99"), comment(**{"from":{"id":"888","username":"AGENCY"}}),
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

    def test_future_word(self):
        self.ig.media.return_value = [media(caption="За консультацией Jupiter напишите «ПОЛКА» в комментариях.")]
        self.ig.comments.return_value = [comment(text="полка!")]
        self.poll()
        self.ig.send.assert_called_once_with("200", dm.FALLBACK.format("ПОЛКА"))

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
        with patch.object(dm.Windows, "load", side_effect=[state(),state(),off]), \
              patch.object(dm.time, "sleep") as pause, patch.object(dm, "poll", return_value=True) as check:
            dm.run(False, "workflow_run")
            pause.assert_not_called()
            dm.run(True, "workflow_run")
            pause.assert_called_once_with(15)
            self.assertEqual(check.call_count, 2)

    def test_wakeup_gets_one_extra_read(self):
        with patch.object(dm.Windows, "load", return_value=state()), \
              patch.object(dm.time, "sleep") as pause, patch.object(dm, "poll", return_value=False) as check:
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


if __name__ == "__main__":
    unittest.main()
