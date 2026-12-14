"""Regression checks for Instagram daily digest. No network or publishing."""
import unittest
from datetime import date, datetime
from unittest.mock import Mock, patch

import instagram_digest as digest


def jpeg_header(width, height):
    # Minimal SOI, APP, SOF0 (one component) and EOI for the metadata parser.
    return (b"\xff\xd8\xff\xe0\x00\x04xx\xff\xc0\x00\x0b\x08"
            + height.to_bytes(2, "big") + width.to_bytes(2, "big")
            + b"\x01\x01\x11\x00\xff\xd9")


class DigestTests(unittest.TestCase):
    def test_cover_formats(self):
        for size, expected in [((1080, 1350), "4:5"), ((1080, 1080), "1:1"),
                               ((1280, 720), None), ((0, 0), None)]:
            with self.subTest(size=size):
                self.assertEqual(digest.cover_format(jpeg_header(*size)), expected)
        for data in (b"<html>", b"\xff\xd8\xff\xd9", jpeg_header(1080, 1350)[:-2]):
            self.assertIsNone(digest.cover_format(data))

    def test_missing_and_invalid_covers_are_different(self):
        post = {"id": "test"}
        with patch.object(digest, "http", return_value=(404, b"")):
            self.assertIsNone(digest.cover(post))
        with patch.object(digest, "http", return_value=(200, b"not a JPEG")):
            with self.assertRaises(ValueError):
                digest.cover(post)

    def test_detail_only_with_matching_single_cover(self):
        items = [({"id": "test"}, jpeg_header(1080, 1350))]
        self.assertIsNone(digest.detail_for(items + items))
        with patch.object(digest.Path, "is_file", return_value=False):
            self.assertIsNone(digest.detail_for(items))
        with patch.object(digest.Path, "is_file", return_value=True):
            with patch.object(digest.Path, "read_bytes", return_value=jpeg_header(1080, 1350)):
                self.assertEqual(str(digest.detail_for(items)), "ig/digest-details/test.jpg")
            with patch.object(digest.Path, "read_bytes", return_value=jpeg_header(1080, 1080)):
                self.assertIsNone(digest.detail_for(items))

    def test_missed_edition_does_not_consume_new_day(self):
        day = date(2026, 12, 12)
        yesterday = date(2026, 12, 11)
        state, posted = {}, []
        pending = {"ids": ["a", "b"], "creation_id": "c", "day": yesterday.isoformat(), "makeup": True}
        with patch.object(digest, "persist"):
            digest.confirm(state, posted, pending, day, "one")
        last = state["last_digest"]
        self.assertEqual(posted, ["a", "b"])
        self.assertEqual(last["published_on"], day.isoformat())
        row = dict(id="one", timestamp="2026-12-12T15:00:00+00:00",
                   caption=digest.DIGEST_PREFIX + "11.12.2026\n\n1. Ozon")
        self.assertTrue(digest.digest_in_feed([row], yesterday, last))
        self.assertFalse(digest.digest_in_feed([row], day, last))
        self.assertTrue(digest.digest_in_feed([dict(row, id="unknown")], day, last))
        current = dict(row, id="two", caption=digest.DIGEST_PREFIX + "12.12.2026")
        self.assertTrue(digest.digest_in_feed([row, current], day, last))

    def test_mixed_shapes_keep_largest_group_and_do_not_repost(self):
        posts = [dict(id=str(n), text="Тест.", title="Пример", source="Jupiter Agency") for n in range(3)]
        db = {digest.STATE: {}, digest.POSTED: []}
        graph = Mock()
        graph.recent.return_value = []
        graph.status.return_value = "FINISHED"
        graph.publish.return_value = "published"
        graph.request.return_value = dict(media_type="CAROUSEL_ALBUM", permalink="test", timestamp="test",
                                          children={"data": [{}, {}]})
        with (patch.object(digest, "load_json", side_effect=lambda path, default: db[path]),
              patch.object(digest, "persist"),
              patch.object(digest, "candidates", return_value=posts),
              patch.object(digest, "cover", side_effect=[jpeg_header(1080, 1080)] + [jpeg_header(1080, 1350)] * 2),
              patch.object(digest, "host_images", return_value=["a", "b"]) as host,
              patch.object(digest, "create_container", return_value="container")):
            for hour in (21, 22, 23):
                digest.run(datetime(2026, 12, 12, hour, 30, tzinfo=digest.MSK), graph)
            self.assertEqual([p["id"] for p, _ in host.call_args.args[0]], ["1", "2"])
            self.assertEqual(db[digest.POSTED], ["1", "2"])
            graph.publish.assert_called_once_with("container")


class SlideCopyTests(unittest.TestCase):
    day = date(2026, 12, 14)

    def setUp(self):
        self.post = dict(
            id="2026-12-14-turnover", source="Retail.ru",
            title="Осенью оборот на Wildberries вырос на 28%, на Ozon — на 27%",
            text=("Повышать ли расходы на рекламу?\n\n"
                  "За осень оборот продавцов на Wildberries вырос на 28%, на Ozon — на 27% год к году.\n\n"
                  "Допустим, с кружки осталось 192 ₽ вместо 200 ₽."),
            takeaway="При затратах 948 ₽ лимит на рекламу составит 132 ₽.",
            vk=dict(before="200 ₽ с выкупа", after="192 ₽ с выкупа"))
        self.card = dict(kind="news", title="Как вырос оборот продавцов за осень?",
                         fact="На Wildberries оборот вырос на 28%, на Ozon — на 27% год к году.",
                         action="Сравните число выкупов за обе осени.")

    def test_no_vk_values_or_detached_budget_on_news_cover_or_caption(self):
        wb = dict(id="wb", title="Wildberries вводит «Безопасную сделку» на бирже карточек",
                  text=("Перед сделкой на бирже карточек Wildberries сверьте остаток.\n\n"
                        "Wildberries анонсировал «Безопасную сделку». Деньги поступят после переноса карточки.\n\n"
                        "Допустим, каждый органайзер стоит 900 ₽."),
                  takeaway="В примере 100 штук по 900 ₽.", vk=dict(before="900 ₽", after="950 ₽"))
        posts = [self.post, wb]
        image = jpeg_header(1080, 1350)
        with (patch.object(digest, "cover", return_value=image),
              patch.object(digest.instagram_card, "render") as render):
            self.assertEqual(list(digest.prepared_covers(posts)), [(p, image, False) for p in posts])
            render.assert_not_called()
        caption = digest.digest_caption(self.day, posts)
        self.assertIn("27% год к году", caption)
        self.assertIn("после переноса карточки", caption)
        self.assertNotIn("₽", caption)
        self.assertNotIn("рекламу", caption)

    def test_only_supported_specific_copy_replaces_a_portrait(self):
        post = dict(self.post, instagram=self.card)
        self.assertIsNotNone(digest.instagram_card.draft(post))
        caption = digest.digest_caption(self.day, [post])
        for k in ("title", "fact", "action"):
            self.assertEqual(caption.count(self.card[k]), 1)
        self.assertNotIn("132", caption)
        square = jpeg_header(1080, 1080)
        portrait = jpeg_header(1080, 1350)
        with (patch.object(digest, "cover", side_effect=[square, portrait]),
              patch.object(digest.instagram_card, "render", return_value=portrait) as render):
            rows = list(digest.prepared_covers([post.copy(), post]))
            render.assert_called_once_with(post)
            self.assertEqual(rows[0][1], square)
            self.assertEqual(rows[1][1], portrait)

    def test_unrelated_numbers_and_malformed_drafts_fall_back(self):
        for invalid in [dict(action="Отложите 132 ₽."), dict(fact="На WB остаётся 192 ₽."),
                        dict(fact="Оборот вырос на 28 ₽."), dict(fact="Откройте https://example.com"),
                        dict(fact="В примере оборот вырос на 28%."), dict(fact="а" * 211),
                        dict(title=""), dict(kind=[]), dict(action="Напишите в боте.")]:
            with self.subTest(invalid=invalid):
                post = dict(self.post, instagram={**self.card, **invalid})
                self.assertIsNone(digest.instagram_card.draft(post))
                self.assertEqual(digest.instagram_card.copy_for(post).title, self.post["title"])

    def test_example_stays_labelled_and_no_action_without_context(self):
        card = dict(kind="example", title="Сколько осталось с кружки?",
                    fact="С выкупа осталось 192 ₽ вместо 200 ₽.", action="Проверьте расходы.")
        post = dict(self.post, instagram=card)
        caption = digest.digest_caption(self.day, [post])
        self.assertIn("Условный пример. " + card["fact"], caption)
        long = dict(self.card, fact="Данные за осень. " + "На Wildberries оборот вырос на 28%. " * 5)
        posts = [dict(self.post, instagram=long, source="Источник " + str(i)) for i in range(10)]
        caption = digest.digest_caption(self.day, posts)
        self.assertLessEqual(len(caption), 2200)
        self.assertEqual(caption.count(long["title"]), 10)
        self.assertIn(long["fact"].strip(), caption)
        for block in caption.split("\n\n")[1:]:
            if long["action"] in block:
                self.assertIn(long["fact"].strip(), block)

    def test_legacy_example_keeps_setup_and_result_together(self):
        post = dict(id="china-blanket", title="Окупится ли упаковка пледов?",
                    text=("Условный пример. Стоит ли платить за упаковку пледов 90 ₽?\n\n"
                          "Доставка дешевеет на 120 ₽. После доплаты экономим 30 ₽.\n\n"
                          "Оставьте заявку в боте."))
        slide = digest.instagram_card.copy_for(post)
        self.assertEqual(slide.kind, "example")
        self.assertIn("90 ₽", slide.fact)
        self.assertIn("30 ₽", slide.fact)
        self.assertNotIn("боте", slide.fact)

    def test_no_fallback_without_telegram_match(self):
        with (patch.object(digest, "cover", return_value=None),
              patch.object(digest, "public_feed", return_value=[]),
              patch.object(digest, "matches", return_value=False),
              patch.object(digest.instagram_card, "render") as render):
            post = dict(self.post, instagram=self.card)
            self.assertIsNone(next(digest.prepared_covers([post]))[1])
            render.assert_not_called()


if __name__ == "__main__":
    unittest.main()
