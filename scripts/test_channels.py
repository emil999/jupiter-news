from datetime import datetime
import unittest
from unittest.mock import patch

import channel_check as cc
import instagram_digest as ig


class CrossChannelTest(unittest.TestCase):
    def setUp(self):
        self.body = "Пример закупки. " + "Проверяем содержимое партии и условия доставки. " * 3
        self.post = dict(id="test", text=self.body, created_at="2026-12-13T10:00:00+03:00",
                         title="Новый расчёт", takeaway="Проверьте цену поставки.")
        self.rows = [("https://t.me/jupiteragency/1", datetime.fromisoformat("2026-12-13T10:05:00+03:00"),
                      "Заголовок\n" + self.body + " #тест")]

    def test_exact_body_required(self):
        self.assertEqual(len(cc.matches(self.post, self.rows)), 1)
        self.assertFalse(cc.matches(dict(self.post, text=self.body + "Товар."), self.rows))
        self.assertFalse(cc.matches(dict(self.post, created_at="2026-12-14T08:00:00+03:00"), self.rows))
        self.assertFalse(cc.matches(self.post, [(u, d, cc.HEADLINE+t) for u, d, t in self.rows]))

    def test_max_no_eval(self):
        fixture = r'posts:[{id:15,link:"https://max.ru/id771780763415_biz/Aa2",createdAt:"2026-12-12T14:00:00.000Z",updatedAt:"2026-12-12T14:00:00.000Z",text:"тема\n\"текст\""}]'
        row, = cc.max_posts(fixture)
        self.assertEqual(row[1].hour, 17)
        self.assertEqual(row[2], 'тема\n"текст"')

    @patch.object(ig, "cover", return_value=None)
    def test_only_confirmed_fallback(self, cover):
        for rows, expected in (([], None), (self.rows, "4:5")):
            with patch.object(ig, "public_feed", return_value=rows):
                (_, data, _), = ig.prepared_covers([self.post])
                self.assertEqual(ig.cover_format(data), expected)

    @patch.object(ig, "cover", return_value=None)
    @patch.object(ig, "public_feed", return_value=[])
    def test_preview_read_only(self, *mocks):
        with patch.object(ig, "candidates", return_value=[self.post]), patch.object(ig, "run") as run:
            with patch.object(ig.sys, "argv", ["instagram_digest.py", "--preview"]):
                self.assertEqual(ig.main(), 0)
            run.assert_not_called()
