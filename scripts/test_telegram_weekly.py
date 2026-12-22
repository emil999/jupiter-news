"""Network-free tests, including delivery with a lost sendPhoto response."""
import hashlib
import io
import json
import os
import unittest
import urllib.error
from datetime import date, datetime, timedelta
from unittest.mock import Mock, call, patch

import telegram_weekly as weekly
from telegram_bot import BotRejected, Telegram


def at(iso):
    return datetime.fromisoformat(iso).replace(tzinfo=weekly.MSK)


class Fixture:

    def setUp(self):
        self.start = date(2026, 12, 7)
        self.key = self.start.isoformat()
        self.issue = {
            "week_start": self.key,
            "items": [{"title": f"Тема {n}", "post_id": n} for n in range(8, 0, -1)],
        }
        self.posts = {i: {"text": "Источник"} for i in range(1, 9)}
        self.now = at("2026-12-13T21:00")
        self.state = {}


class WeeklyTests(Fixture, unittest.TestCase):
    def test_calendar_and_schedule(self):
        for stamp, expected in (("2026-12-12T21:00", False), ("2026-12-13T20:59", False),
                                ("2026-12-13T21:00", True), ("2026-12-13T23:59", True),
                                ("2026-12-14T00:00", False), ("2026-12-20T21:00", False)):
            self.assertEqual(weekly.due(self.start, at(stamp)), expected)
        self.assertTrue(weekly.due(date(2026, 12, 28), at("2027-01-03T21:00")))

    def test_public_page_and_midnight(self):
        def row(num, stamp):
            return (f'<div data-post="jupiteragency/{num}"><div class="tgme_widget_message_text js-message_text">'
                    f'<b>Новости</b><br/>товаров &amp; услуг</div><time datetime="{stamp}+00:00"></time></div>')
        fetch = Mock(side_effect=[row(4, "2026-12-13T21:00") + row(3, "2026-12-13T20:59"),
                                  row(2, "2026-12-06T21:00") + row(1, "2026-12-06T20:59")])
        posts = weekly.sources(self.start, fetch)
        self.assertEqual(set(posts), {2, 3})
        self.assertEqual(posts[2]["text"], "Новости товаров & услуг")
        self.assertEqual(fetch.call_args.args[0], weekly.FEED + "?before=3")
        with self.assertRaises(RuntimeError):
            weekly.sources(self.start, lambda url: "<html></html>")

    def test_message(self):
        self.issue["items"][0]["title"] = "Маржа < 10% & расходы"
        result = weekly.render(self.issue, self.posts)
        self.assertTrue(result.startswith("<b>Главное для селлеров за неделю</b>\n\n• "))
        self.assertTrue(result.endswith(weekly.FORWARD))
        self.assertIn('href="https://jupiteragency.ru/novosti/?utm_source=telegram&amp;utm_medium=social', result)
        self.assertIn('utm_campaign=weekly_' + self.issue["week_start"] + '&amp;utm_content=news"', result)
        self.assertIn('href="https://jupiteragency.ru/kalkulyator-yunit-ekonomiki/?utm_source=telegram', result)
        self.assertIn('utm_content=profit"', result)
        self.assertEqual(result.count("• "), 8)
        self.assertEqual(result.count("<a "), 10)
        self.assertIn("Маржа &lt; 10% &amp; расходы", result)
        self.assertEqual(result.count("https://t.me/jupiteragency/"), 8)
        for key, value in (("post_id", 9), ("post_id", 2), ("post_id", True), ("title", "Тема 2"),
                           ("title", "https://example.org"), ("title", "🙋" * 2048), ("title", "")):
            item = self.issue["items"][0]
            prev = item[key]
            with self.subTest(value=str(value)[:20]), self.assertRaises(ValueError):
                item[key] = value
                weekly.render(self.issue, self.posts)
            item[key] = prev

    def test_caption_limit_is_applied_after_html(self):
        for i, item in enumerate(self.issue["items"]):
            item["title"] = str(i) + "&" * 79
        self.assertEqual(weekly.render(self.issue).count("• "), 8)
        self.issue["items"][0]["title"] = "🙋" * 200
        with self.assertRaisesRegex(ValueError, "1024"):
            weekly.render(self.issue)

    def test_requires_eight_news_newest_first(self):
        self.issue["items"].reverse()
        with self.assertRaisesRegex(ValueError, "новых к старым"):
            weekly.render(self.issue, self.posts)
        self.issue["items"].reverse()
        self.issue["items"].pop()
        with self.assertRaisesRegex(ValueError, "восемь"):
            weekly.render(self.issue, self.posts)

    def test_telegram_server_error_is_ambiguous(self):
        with patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "123:abc"}):
            for code, error_type in [(400, BotRejected), (500, RuntimeError)]:
                reply = io.BytesIO(json.dumps({"ok": False, "error_code": code}).encode())
                with patch("urllib.request.urlopen", return_value=reply), self.assertRaises(RuntimeError) as err:
                    Telegram().call("sendMessage")
                self.assertIs(type(err.exception), error_type)
                self.assertNotIn("123:abc", str(err.exception))


class RetryTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "123:abc"})
        env.start()
        self.addCleanup(env.stop)
        self.bot = Telegram()
        for attr, path in (("open", "urllib.request.urlopen"), ("sleep", "telegram_bot.time.sleep"),
                           ("output", "telegram_bot.print")):
            mock = patch(path)
            setattr(self, attr, mock.start())
            self.addCleanup(mock.stop)

    def reply(self, **fields):
        return io.BytesIO(json.dumps(dict(ok=True, result=fields)).encode())

    def error(self, code, wait=None):
        data = {"ok": False, "error_code": code, "parameters": {"retry_after": wait}}
        return urllib.error.HTTPError("https://invalid/123:abc", code, "", {},
                                      io.BytesIO(json.dumps(data).encode()))

    def test_getchat_timeout_and_rate_limit_then_verify(self):
        self.open.side_effect = [self.reply(id=1), TimeoutError(), self.error(429, 7),
                                 self.reply(id=-10, type="channel", username="jupiteragency"),
                                 self.reply(status="administrator", can_post_messages=True)]
        self.assertEqual(self.bot.verify(), -10)
        methods = [req.args[0].full_url.split("/")[-1] for req in self.open.call_args_list]
        self.assertEqual(methods, ["getMe", "getChat", "getChat", "getChat", "getChatMember"])
        self.assertEqual(self.sleep.call_args_list, [call(2), call(7)])

    def test_bad_json_and_server_error_have_a_limit(self):
        self.open.side_effect = [io.BytesIO(b""), self.error(503), TimeoutError("123:abc")]
        with self.assertRaises(RuntimeError) as error:
            self.bot.call("getMe")
        self.assertNotIn("123:abc", str(error.exception))
        self.assertEqual(self.open.call_count, 3)
        self.assertEqual(self.sleep.call_args_list, [call(2), call(5)])

    def test_access_denied_and_long_cooldown(self):
        for error, kind in [(self.error(403), BotRejected), (self.error(429, 90), RuntimeError)]:
            self.open.reset_mock()
            self.open.side_effect = error
            with self.assertRaises(kind):
                self.bot.call("getChatMember")
            self.open.assert_called_once()
            self.sleep.assert_not_called()

    def test_send_does_not_retry(self):
        for error in (TimeoutError(), self.error(503), self.error(429, 3), io.BytesIO(b"bad json")):
            self.open.reset_mock()
            self.open.side_effect = [error, self.reply(message_id=7)]
            with self.assertRaises(RuntimeError):
                self.bot.call("sendMessage", text="test")
            self.open.assert_called_once()
            self.sleep.assert_not_called()

    def test_binary_upload_keeps_caption_and_photo(self):
        from email import policy
        from email.parser import BytesParser
        self.open.return_value = self.reply(message_id=7)
        caption = '<b>Заголовок</b>' + '\n' + '<a href="https://t.me/jupiteragency/123">1 &amp; 2</a>'
        jpeg = weekly.cover()
        self.bot.call("sendPhoto", chat_id=-10, photo=jpeg, caption=caption, parse_mode="HTML")
        self.open.assert_called_once()
        req = self.open.call_args.args[0]
        self.assertTrue(req.full_url.endswith("/sendPhoto"))
        head = ("Content-Type: " + req.get_header("Content-type") + "\r\n\r\n").encode("ascii")
        parts = BytesParser(policy=policy.default).parsebytes(head + req.data)
        fields = {p.get_param("name", header="content-disposition"): p for p in parts.iter_parts()}
        self.assertEqual(set(fields), {"caption", "chat_id", "photo", "parse_mode"})
        self.assertEqual(fields["photo"].get_content_type(), "image/jpeg")
        self.assertEqual(fields["photo"].get_payload(decode=True), jpeg)
        self.assertEqual(fields["caption"].get_payload(decode=True).decode("utf-8"), caption)
        self.assertEqual(fields["chat_id"].get_payload(), "-10")
        self.assertEqual(fields["parse_mode"].get_payload(), "HTML")

    def test_upload_timeout_does_not_send_text_or_retry(self):
        self.open.side_effect = TimeoutError("123:abc")
        with self.assertRaisesRegex(RuntimeError, "sendPhoto") as err:
            self.bot.call("sendPhoto", chat_id=-10, photo=weekly.cover(), caption="Тема", parse_mode="HTML")
        self.assertNotIn("123:abc", str(err.exception))
        self.open.assert_called_once()
        self.sleep.assert_not_called()

    def test_public_page_retry(self):
        fetch = Mock(side_effect=[TimeoutError(), '<div data-post="jupiteragency/1">'
                                  '<div class="tgme_widget_message_text">Пример</div>'
                                  '<time datetime="2026-12-13T20:59+00:00"></time></div>'])
        self.assertEqual(weekly.sources(date(2026, 12, 7), fetch)[1]["text"], "Пример")
        self.assertEqual(fetch.call_count, 2)


class DeliveryTests(Fixture, unittest.TestCase):
    def run_issue(self, failure=None, save_error=False):
        order = []

        def write(state, key, record):
            if save_error:
                raise RuntimeError("push failed")
            state[key] = record
            order.append(record["status"])

        def send(method, **params):
            self.assertEqual(method, "sendPhoto")
            self.assertEqual(params["chat_id"], -12345)
            self.assertEqual(params["caption"], weekly.render(self.issue))
            self.assertEqual(params["photo"], weekly.cover())
            self.assertEqual(params["parse_mode"], "HTML")
            self.assertNotIn("text", params)
            order.append(method)
            if failure:
                raise failure
            return {"message_id": 100, "chat": {"id": -12345}}

        with patch.object(weekly, "Telegram") as bot, patch.object(weekly, "sources", return_value=self.posts), \
                patch.object(weekly, "save", side_effect=write):
            self.bot = bot.return_value
            self.bot.verify.return_value = -12345
            self.bot.call.side_effect = send
            with patch("sys.stdout", new_callable=io.StringIO):
                weekly.publish(self.issue, self.state, lambda: self.now)
        return order

    def test_exactly_once(self):
        self.assertEqual(self.run_issue(), ["pending", "sendPhoto", "sent"])
        self.assertEqual(self.run_issue(), [])
        self.assertEqual(self.state[self.key]["message_id"], 100)

    def test_lost_response_and_recovery(self):
        with self.assertRaises(TimeoutError):
            self.run_issue(TimeoutError())
        self.assertEqual(self.state[self.key]["status"], "pending")
        with self.assertRaisesRegex(RuntimeError, "заблокирован"):
            self.run_issue()
        self.bot.call.assert_not_called()
        self.posts[99] = {"text": weekly.HEADLINE + " • Ссылка"}
        self.assertEqual(self.run_issue(), ["sent"])
        self.assertEqual(self.state[self.key]["message_id"], 99)

    def test_explicit_rejection(self):
        with self.assertRaises(BotRejected):
            self.run_issue(BotRejected())
        self.assertEqual(self.state[self.key]["status"], "rejected")
        self.assertEqual(self.run_issue(), ["pending", "sendPhoto", "sent"])

    def test_invalid_cover_stops_before_reservation(self):
        with patch.object(weekly.Path, "read_bytes", return_value=b"not a jpeg"), self.assertRaises(ValueError):
            self.run_issue()
        self.assertEqual(self.state, {})
        self.bot.call.assert_not_called()
        self.bot.verify.assert_not_called()

    def test_no_send_without_reservation(self):
        with self.assertRaisesRegex(RuntimeError, "push failed"):
            self.run_issue(save_error=True)
        self.bot.call.assert_not_called()

    def test_no_send_outside_slot(self):
        self.now = at("2026-12-13T20:59")
        self.assertEqual(self.run_issue(), [])
        self.bot.verify.assert_not_called()
        self.now = at("2026-12-20T21:00")
        with self.assertRaisesRegex(RuntimeError, "текущую неделю"):
            self.run_issue()
        self.bot.call.assert_not_called()


class CatchupTests(Fixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.now = at("2026-12-15T10:27")
        self.feed = {i: {"text": "Материал", "time": self.start.isoformat()} for i in self.posts}
        self.feed[10] = {"text": "Другая новость", "time": "2026-12-14T09:00:00+03:00"}
        text = weekly.render(self.issue).replace(weekly.HEADLINE, weekly.CATCHUP_TITLE, 1)
        self.expected = text
        for name, value in (("CATCHUP_SHA256", hashlib.sha256(text.encode()).hexdigest()),
                            ("sources", Mock(return_value=self.feed)),
                            ("Telegram", Mock()), ("save", Mock(side_effect=self.write))):
            mock = patch.object(weekly, name, value)
            mock.start()
            self.addCleanup(mock.stop)
        self.bot = weekly.Telegram.return_value
        self.bot.verify.return_value = -10
        self.bot.call.return_value = {"message_id": 11, "chat": {"id": -10}}

    def write(self, state, key, record):
        state[key] = record

    def send(self):
        def advance(seconds):
            self.now += timedelta(seconds=seconds)
        with patch("telegram_weekly.time.sleep", side_effect=advance), patch("sys.stdout", new_callable=io.StringIO):
            weekly.publish(self.issue, self.state, lambda: self.now, catchup=True)

    def test_wait_for_exact_minute_and_send_once(self):
        self.send()
        self.assertEqual(self.now, weekly.CATCHUP_TIME)
        self.bot.call.assert_called_once()
        self.assertEqual(self.bot.call.call_args.kwargs["text"], self.expected)
        self.assertEqual(self.state[self.key], {"status": "sent", "message_id": 11})
        self.send()
        self.bot.call.assert_called_once()

    def test_no_early_late_changed_or_unarmed_delivery(self):
        for stamp in ("2026-12-15T10:25:59", "2026-12-15T10:31", "2026-12-16T10:30"):
            self.now = at(stamp)
            with self.assertRaises(RuntimeError):
                self.send()
        self.now = weekly.CATCHUP_TIME
        with patch("sys.stdout", new_callable=io.StringIO):
            weekly.publish(self.issue, self.state, lambda: self.now)
        self.issue["items"][0]["title"] = "Изменение"
        with self.assertRaises(RuntimeError):
            self.send()
        self.bot.call.assert_not_called()

    def test_external_post_and_lost_response(self):
        self.bot.call.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            self.send()
        self.assertEqual(self.state[self.key]["status"], "pending")
        with self.assertRaisesRegex(RuntimeError, "заблокирован"):
            self.send()
        titles = " • ".join(x["title"] for x in self.issue["items"])
        self.feed[12] = {"text": weekly.CATCHUP_TITLE + " • " + titles, "time": self.now.isoformat()}
        self.send()
        self.assertEqual(self.state[self.key], {"status": "sent", "message_id": 12})
        self.bot.call.assert_called_once()

    def test_stale_ambiguous_or_wrong_week_feed(self):
        recent = self.feed.pop(10)
        with self.assertRaises(RuntimeError):
            self.send()
        self.feed[10] = {"text": weekly.HEADLINE, "time": recent["time"]}
        with self.assertRaises(RuntimeError):
            self.send()
        self.feed[10] = recent
        self.feed[1]["time"] = recent["time"]
        with self.assertRaises(ValueError):
            self.send()
        self.bot.call.assert_not_called()

    def test_next_sunday_still_publishes(self):
        self.feed[11] = {"text": weekly.CATCHUP_TITLE, "time": self.now.isoformat()}
        self.issue["week_start"] = "2026-12-14"
        for i in self.posts:
            self.feed[i]["time"] = "2026-12-17T17:00:00+03:00"
        with patch("sys.stdout", new_callable=io.StringIO):
            weekly.publish(self.issue, self.state, lambda: at("2026-12-20T21:00"))
        self.bot.call.assert_called_once()
        self.assertTrue(self.bot.call.call_args.kwargs["caption"].startswith(f"<b>{weekly.HEADLINE}</b>"))
        self.assertIn("2026-12-14", self.state)

    def test_only_dedicated_signal_on_main(self):
        env = dict(GITHUB_REPOSITORY="emil999/jupiter-news", GITHUB_REF="refs/heads/main",
                   GITHUB_EVENT_NAME="push", GITHUB_EVENT_PATH="event.json", GITHUB_RUN_ATTEMPT="1")
        payload = json.dumps({"head_commit": {"message": weekly.CATCHUP_COMMIT}})
        with patch.dict(os.environ, env), patch.object(weekly.Path, "read_text") as read:
            read.side_effect = [payload, weekly.CATCHUP_TIME.isoformat()]
            self.assertTrue(weekly.catchup_push())
            read.side_effect = [json.dumps({"head_commit": {"message": "Telegram weekly: ordinary"}})]
            self.assertFalse(weekly.catchup_push())
            read.side_effect = [payload, "wrong marker"]
            with self.assertRaises(RuntimeError):
                weekly.catchup_push()
            os.environ["GITHUB_RUN_ATTEMPT"] = "2"
            read.side_effect = [payload]
            with self.assertRaises(RuntimeError):
                weekly.catchup_push()
            os.environ["GITHUB_EVENT_NAME"] = "schedule"
            self.assertFalse(weekly.catchup_push())


if __name__ == "__main__":
    unittest.main()
