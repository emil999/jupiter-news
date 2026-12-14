"""Offline tests. Never contact a channel, even on the send path."""
import io
import json
import os
import sys
import unittest
from contextlib import redirect_stdout
from email.parser import BytesParser
from email.policy import default
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import jupiter_intro as intro


class IntroTest(unittest.TestCase):
    def setUp(self):
        env = {"TELEGRAM_BOT_TOKEN": "1:offline", "MAX_BOT_TOKEN": "offline",
               "GH_TOKEN": "offline", "GITHUB_RUN_ID": "123"}
        for p in (patch.dict(os.environ, env, clear=True), patch.object(intro, "request"),
                  patch.object(intro.time, "time", return_value=intro.START),
                  patch.object(intro.time, "sleep"), redirect_stdout(io.StringIO())):
            p.__enter__()
            self.addCleanup(p.__exit__, None, None, None)
        self.materials = intro.materials()

    def test_early_and_expired(self):
        for t in (intro.START - 0.1, intro.START + 600, intro.START + 86400):
            intro.time.time.return_value = t
            for send in [intro.send_telegram, intro.send_max]:
                with self.assertRaises(intro.Stop):
                    send(-1, *self.materials)
        intro.request.assert_not_called()

    def test_telegram_single_attachment_and_six_links(self):
        post, photo = self.materials
        data, headers = intro.telegram_payload(-1, post, photo)
        msg = BytesParser(policy=default).parsebytes(
            b"Content-Type: " + headers["Content-Type"].encode() + b"\r\n\r\n" + data)
        parts = {p.get_param("name", header="Content-Disposition"): p.get_payload(decode=True)
                 for p in msg.iter_parts()}
        self.assertEqual(set(parts), {"chat_id", "rich_message", "cover"})
        self.assertEqual(parts["cover"], photo)
        rich = json.loads(parts["rich_message"])
        self.assertEqual(rich["media"][0]["media"]["media"], "attach://cover")
        self.assertEqual(rich["html"].count("<a href="), 6)
        self.assertEqual(rich["html"].count("<img "), 1)
        restored = rich["html"].split("<p>", 1)[1][:-4].replace("</p><p>", "\n\n").replace("<br>", "\n")
        self.assertEqual(restored, post)

    def test_max_single_message(self):
        intro.request.return_value = {"message": {
            "recipient": {"chat_id": -1}, "url": intro.MAX_URL + "/sample",
            "body": {"mid": "mid.one", "attachments": [{"type": "image"}]},
            "timestamp": intro.START * 1000}}
        self.assertEqual(intro.send_max(-1, *self.materials),
                         ("mid.one", intro.MAX_URL + "/sample", intro.START, True))
        _, url, verb, data, _ = intro.request.call_args.args
        self.assertIn("chat_id=-1&", url)
        self.assertEqual(verb, "POST")
        self.assertEqual(data["text"], self.materials[0])
        self.assertEqual(data["attachments"], [{"type": "image", "payload": {"url": intro.COVER}}])

    def test_missing_max_does_not_block_telegram(self):
        os.environ.pop("MAX_BOT_TOKEN")
        with patch.object(intro, "new_attempt", return_value=(-1, True, {}, "x")) as reserve, \
                patch.object(intro, "deliver") as deliver:
            self.assertEqual(intro.publish(self.materials), 0)
            self.assertEqual(reserve.call_count, 1)
            self.assertEqual(deliver.call_count, 1)
            self.assertEqual(deliver.call_args.args[0], "telegram")

    def test_conflict_blocks_send(self):
        os.environ.pop("MAX_BOT_TOKEN")
        intro.request.side_effect = intro.Stop("conflict")
        with patch.object(intro, "check_telegram", return_value=(-1, True)), \
                patch.object(intro, "send_telegram") as send:
            with self.assertRaises(intro.Stop):
                intro.publish(self.materials)
            send.assert_not_called()

    def test_ambiguous_send_keeps_pending(self):
        send = Mock(side_effect=TimeoutError)
        pin = Mock()
        record = {"status": "pending"}
        with self.assertRaises(TimeoutError):
            intro.deliver("telegram", (-1, True, record, "x"), self.materials, send, pin)
        send.assert_called_once()
        pin.assert_not_called()
        self.assertEqual(record["status"], "pending")
        intro.request.assert_not_called()

    def test_confirmed_send_is_recorded_even_if_pin_fails(self):
        for pin_result, expected in [(True, "pinned"), (False, "sent"), (TimeoutError(), "sent")]:
            send = Mock(return_value=(9, "https://t.me/jupiteragency/9", intro.START, True))
            pin = Mock(return_value=pin_result)
            if isinstance(pin_result, Exception):
                pin.side_effect = pin_result
            with patch.object(intro, "save") as save:
                args = ("telegram", (-1, True, {}, "sha"), self.materials, send, pin)
                if pin_result is True:
                    intro.deliver(*args)
                else:
                    with self.assertRaises((TimeoutError, intro.Stop)):
                        intro.deliver(*args)
                send.assert_called_once()
                pin.assert_called_once_with(-1, 9)
                save.assert_called_once()
                self.assertEqual(save.call_args.args[1]["status"], expected)
                self.assertEqual(save.call_args.args[2], "sha")

    def test_pin_requires_matching_id(self):
        intro.request.return_value = {"ok": True, "result": True}
        with patch.object(intro.Telegram, "call",
                          return_value={"id": -1, "pinned_message": {"message_id": 6}}):
            self.assertFalse(intro.pin_telegram(-1, 5))
            self.assertTrue(intro.pin_telegram(-1, 6))

    def test_max_pin_is_manual_even_for_an_admin(self):
        send = Mock(return_value=("mid.6", intro.MAX_URL + "/sample", intro.START, True))
        pin = Mock()
        with patch.object(intro, "save") as save:
            intro.deliver("max", (-1, True, {}, "sha"), self.materials, send, pin)
        send.assert_called_once()
        pin.assert_not_called()
        intro.request.assert_not_called()
        self.assertEqual(save.call_args.args[1]["status"], "sent")
