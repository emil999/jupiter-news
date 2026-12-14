"""Network-free tests, including delivery with a lost sendMessage response."""
import io
import json
import os
import unittest
import urllib.error
from datetime import date, datetime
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
            self.assertEqual(method, "sendMessage")
            self.assertEqual(params["chat_id"], -12345)
            self.assertEqual(params["link_preview_options"], {"is_disabled": True})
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
        self.assertEqual(self.run_issue(), ["pending", "sendMessage", "sent"])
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
        self.assertEqual(self.run_issue(), ["pending", "sendMessage", "sent"])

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


if __name__ == "__main__":
    unittest.main()
