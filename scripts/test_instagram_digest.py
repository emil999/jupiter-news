"""Regression checks for Instagram daily digest. No network or publishing."""
import copy
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from datetime import date, datetime, timedelta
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
        graph.request.return_value = dict(id="published", media_type="CAROUSEL_ALBUM", permalink="test",
                                          timestamp="2026-12-12T18:30:01Z",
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


class TimedDigestTests(unittest.TestCase):
    day = date(2026, 12, 19)
    start = datetime(2026, 12, 19, 21, 30, tzinfo=digest.MSK)

    def setUp(self):
        self.now = self.start - timedelta(minutes=15)
        self.db = {digest.STATE: {}, digest.POSTED: []}
        self.post = dict(id="story", title="Тест", text="Тест.", source="Jupiter Agency",
                         created_at="2026-12-19T19:41:00+03:00")
        self.sent = []
        self.saved = []
        self.graph = Mock()
        self.graph.recent.return_value = []
        self.graph.status.return_value = "FINISHED"
        self.graph.request.return_value = self.info()
        self.graph.publish.side_effect = self.send
        self.patch("clock", side_effect=lambda: self.now)
        self.patch("wait_until", side_effect=self.advance)
        self.patch("load_json", side_effect=lambda key, _: copy.deepcopy(self.db[key]))
        self.patch("persist", side_effect=self.save)
        self.candidates = self.patch("candidates", side_effect=lambda dt, ids: [] if self.post["id"] in ids else [self.post])
        self.cover = self.patch("cover", return_value=jpeg_header(1080, 1350))
        self.host = self.patch("host_images", return_value=["slide"])
        self.create = self.patch("create_container", return_value="container")
        self.patch("time", sleep=Mock())

    def patch(self, name, **kwargs):
        p = patch.object(digest, name, **kwargs)
        self.addCleanup(p.stop)
        return p.start()

    def info(self):
        return dict(id="published", timestamp="2026-12-19T18:30:02Z",
                    media_type="IMAGE", permalink="https://www.instagram.com/p/example/")

    def advance(self, instant):
        self.now = max(instant, self.now)

    def save(self, state, posted):
        self.db = {digest.STATE: copy.deepcopy(state), digest.POSTED: posted.copy()}
        self.saved.append((self.now, self.db))

    def send(self, cid):
        claim = self.db[digest.STATE]["pending"]
        self.assertEqual(claim["phase"], "submitting")
        self.assertTrue(claim["submission_id"])
        self.assertEqual(cid, claim["creation_id"])
        self.sent.append(self.now)
        return "published"

    def test_gate_dates_and_early_job(self):
        for hour, minute, expected in [(0, 0, self.day), (1, 17, self.day), (2, 59, self.day),
                                       (3, 0, None), (11, 45, None), (19, 14, None),
                                       (19, 15, self.day), (21, 30, self.day), (23, 59, self.day)]:
            now = self.start.replace(hour=hour, minute=minute)
            if hour < 3:
                now += timedelta(days=1)
            self.assertEqual(digest.edition_at(now), expected)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "output"
            with patch.dict(os.environ, GITHUB_OUTPUT=str(out)):
                self.now = self.start.replace(hour=11)
                digest.arm()
                self.assertFalse(out.exists())
                self.now = self.start.replace(hour=19, minute=41)
                digest.arm()
                self.assertEqual(self.now, self.start - timedelta(minutes=15))
                self.assertEqual(out.read_text(), "day=2026-12-19\n")

    def test_clock_and_repeated_timers(self):
        digest.scheduled(self.day, self.graph)
        self.assertEqual(self.sent, [self.start])
        self.assertEqual(self.saved[0][1][digest.STATE]["pending"]["phase"], "prepared")
        self.assertEqual(self.saved[1][1][digest.STATE]["pending"]["phase"], "submitting")
        last = self.db[digest.STATE]["last_digest"]
        self.assertEqual(last["published_at"], "2026-12-19T21:30:02+03:00")
        self.assertEqual(last["permalink"], self.info()["permalink"])
        self.assertEqual(last["slide_count"], 1)
        for minutes in (1, 10, 90, 227):
            self.now = self.start + timedelta(minutes=minutes)
            digest.scheduled(self.day, self.graph)
        self.create.assert_called_once()
        self.graph.publish.assert_called_once_with("container")

    def test_prepared_container_can_resume_without_rebuilding_or_early_send(self):
        digest.run(self.now, self.graph, self.day)
        self.graph.publish.assert_not_called()
        digest.run(self.start, self.graph, self.day)
        self.create.assert_called_once()
        self.graph.publish.assert_called_once()

    def test_delayed_past_midnight_keeps_both_editions_separate(self):
        self.now = datetime(2026, 12, 20, 1, 17, tzinfo=digest.MSK)
        self.graph.request.return_value = dict(self.info(), timestamp=self.now.isoformat())
        new = dict(self.post, id="tomorrow", created_at="2026-12-20T00:02:00+03:00")
        self.candidates.side_effect = lambda dt, ids: [p for p in (self.post, new) if p["id"] not in ids]
        digest.scheduled(self.day, self.graph)
        old = self.db[digest.STATE]["last_digest"]
        self.assertEqual(old["published_on"], "2026-12-20")
        self.assertEqual(old["day"], "2026-12-19")
        self.assertEqual(old["ids"], ["story"])
        self.graph.recent.return_value = [dict(id="published", timestamp=self.now.isoformat(),
                                                caption=digest.DIGEST_PREFIX + "19.12.2026")]
        self.now = self.start + timedelta(days=1)
        self.graph.publish.side_effect = lambda cid: "next"
        self.graph.request.return_value = dict(self.info(), id="next", timestamp=self.now.isoformat())
        digest.scheduled(self.now.date(), self.graph)
        self.assertEqual(self.graph.publish.call_count, 2)
        self.assertEqual(self.db[digest.STATE]["last_digest"]["ids"], ["tomorrow"])

    def test_timeout_without_answer_blocks_resubmission_even_if_finished(self):
        self.graph.publish.side_effect = TimeoutError
        with self.assertRaisesRegex(RuntimeError, "media_publish"):
            digest.scheduled(self.day, self.graph)
        self.assertEqual(self.db[digest.STATE]["pending"]["phase"], "submitting")
        self.now += timedelta(minutes=10)
        with self.assertRaisesRegex(RuntimeError, "повтор запрещён"):
            digest.scheduled(self.day, self.graph)
        self.graph.publish.assert_called_once()
        self.assertEqual(self.db[digest.POSTED], [])

    def test_lost_response_reconciles_exact_caption_instead_of_resending(self):
        def lost(cid):
            self.graph.recent.return_value = [dict(self.info(), caption=self.db[digest.STATE]["pending"]["caption"])]
            raise TimeoutError
        self.graph.publish.side_effect = lost
        digest.scheduled(self.day, self.graph)
        self.assertEqual(self.db[digest.STATE]["last_digest"]["media_id"], "published")
        self.assertEqual(self.db[digest.POSTED], ["story"])
        self.graph.publish.assert_called_once()

    def test_no_post_on_failed_preflight_or_race(self):
        stale = dict(self.info(), caption=digest.DIGEST_PREFIX+"19.12.2026")
        self.graph.recent.side_effect = [[], [stale]]
        with self.assertRaisesRegex(RuntimeError, "Повтор запрещён"):
            digest.scheduled(self.day, self.graph)
        self.graph.publish.assert_not_called()

    def test_published_without_receipt_never_posts_again(self):
        digest.run(self.now, self.graph, self.day)
        self.graph.status.return_value = "PUBLISHED"
        with self.assertRaisesRegex(RuntimeError, "ожидаем ID"):
            digest.run(self.start, self.graph, self.day)
        with self.assertRaisesRegex(RuntimeError, "уже опубликован"):
            digest.run(self.start, self.graph, self.day)
        self.graph.publish.assert_not_called()

    def test_no_materials_is_not_a_successful_publication(self):
        self.candidates.side_effect = lambda dt, ids: []
        with self.assertRaises(digest.NoMaterials):
            digest.scheduled(self.day, self.graph)
        self.assertEqual(self.candidates.call_count, 4)
        self.graph.publish.assert_not_called()

    def test_no_send_after_failed_claim(self):
        def blocked(state, posted):
            if state["pending"]["phase"] == "submitting":
                raise RuntimeError("Конфликт main")
            self.save(state, posted)
        digest.persist.side_effect = blocked
        with self.assertRaisesRegex(RuntimeError, "Конфликт main"):
            digest.scheduled(self.day, self.graph)
        self.graph.publish.assert_not_called()

    def test_lost_metadata_is_read_again_without_publishing(self):
        self.graph.request.side_effect = [TimeoutError, self.info()]
        with self.assertRaises(TimeoutError):
            digest.scheduled(self.day, self.graph)
        self.assertEqual(self.db[digest.STATE]["last_digest"]["media_id"], "published")
        digest.scheduled(self.day, self.graph)
        self.assertEqual(self.db[digest.STATE]["last_digest"]["slide_count"], 1)
        self.graph.publish.assert_called_once()

    def test_old_job_cannot_send_outside_window(self):
        self.now = self.start + timedelta(hours=6)
        with self.assertRaisesRegex(RuntimeError, "вне окна"):
            digest.scheduled(self.day, self.graph)
        self.graph.publish.assert_not_called()

    def test_expired_parent_is_rebuilt_only_before_an_attempt(self):
        digest.run(self.now, self.graph, self.day)
        self.graph.status.side_effect = ["EXPIRED", "FINISHED", "FINISHED"]
        self.create.return_value = "fresh"
        digest.run(self.start, self.graph, self.day)
        self.assertEqual(self.create.call_count, 2)
        self.graph.publish.assert_called_once_with("fresh")

    def test_legacy_or_attempted_parent_cannot_be_submitted_again(self):
        digest.run(self.now, self.graph, self.day)
        del self.db[digest.STATE]["pending"]["phase"]
        for code in ("FINISHED", "EXPIRED", "ERROR", "IN_PROGRESS"):
            self.graph.status.return_value = code
            with self.assertRaisesRegex(RuntimeError, "повтор запрещён"):
                digest.scheduled(self.day, self.graph)
        self.graph.publish.assert_not_called()

    def test_unresolved_previous_attempt_does_not_repeat_or_block_new_ids(self):
        self.graph.publish.side_effect = TimeoutError
        with self.assertRaises(RuntimeError):
            digest.scheduled(self.day, self.graph)
        self.now += timedelta(days=1)
        self.post = dict(self.post, id="new")
        self.graph.publish.side_effect = self.send
        self.graph.request.return_value = dict(self.info(), timestamp=self.now.isoformat())
        digest.scheduled(self.now.date(), self.graph)
        self.assertIn("story", self.candidates.call_args.args[1])
        self.assertEqual(self.db[digest.POSTED], ["new"])
        self.assertIn(self.day.isoformat(), self.db[digest.STATE]["unresolved"])

    def test_caption_confirmation_uses_the_edition_when_published_next_day(self):
        digest.run(self.now, self.graph, self.day)
        row = dict(self.info(), timestamp="2026-12-19T22:17:02Z",
                   caption=self.db[digest.STATE]["pending"]["caption"])
        self.graph.recent.return_value = [row]
        self.graph.request.return_value = row
        digest.run(self.start+timedelta(hours=4), self.graph, self.day)
        receipt = self.db[digest.STATE]["last_digest"]
        self.assertEqual(receipt["day"], "2026-12-19")
        self.assertEqual(receipt["published_on"], "2026-12-20")
        self.graph.publish.assert_not_called()

    def test_delayed_cover_retries_before_the_deadline(self):
        self.candidates.side_effect = [[], [], [self.post]]
        digest.scheduled(self.day, self.graph)
        self.assertEqual(self.sent, [self.start])
        self.assertEqual(self.candidates.call_count, 3)


class CheckpointTests(unittest.TestCase):
    def test_two_independent_checkouts_cannot_claim_same_edition(self):
        # Exercise real shallow Git clones and non-fast-forward protection
        # only against a fresh on-disk repository. No credentials or networks.
        def git(cwd, *args):
            return subprocess.check_output(["git", *args], cwd=cwd, text=True, stderr=subprocess.PIPE).strip()

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            origin, first, second = [root / name for name in ("origin", "first", "second")]
            git(root, "init", "-q", "--bare", "--initial-branch=main", str(origin))
            git(root, "init", "-q", "--initial-branch=main", str(first))
            (first / digest.STATE).write_text("{}\n")
            (first / digest.POSTED).write_text("[]\n")
            git(first, "add", ".")
            git(first, "-c", "user.name=Test", "-c", "user.email=t@example.invalid", "commit", "-m", "seed")
            git(first, "remote", "add", "origin", origin.as_uri())
            git(first, "push", "origin", "HEAD:main")
            git(root, "clone", "--depth=1", origin.as_uri(), str(second))
            previous = Path.cwd()
            try:
                os.chdir(first)
                (first/"other.txt").write_text("independent change\n")
                digest.checkpoint("other", ["other.txt"])
                os.chdir(second)
                digest.persist({"pending": {"submission_id": "winner"}}, [])
                os.chdir(first)
                with self.assertRaises(subprocess.CalledProcessError):
                    digest.persist({"pending": {"submission_id": "stale"}}, [])
            finally:
                os.chdir(previous)
            receipt = git(origin, "show", "main:" + digest.STATE)
            self.assertIn("winner", receipt)
            self.assertNotIn("stale", receipt)
            self.assertEqual(git(origin, "show", "main:other.txt"), "independent change")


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

    def test_one_invitation_matches_the_whole_edition(self):
        day = date(2026, 12, 21)
        news = dict(self.post, instagram=self.card)
        china = dict(news, id="2026-12-21-china-bag", source="Jupiter Agency")
        for posts, word in (([news], "РАЗБОР"), ([china, china], "КИТАЙ"),
                            ([news, china], "РАСЧЁТ"), ([china, news], "РАСЧЁТ")):
            caption = digest.digest_caption(day, posts)
            self.assertEqual(caption.count("в комментариях"), 1)
            self.assertIn(f"«{word}»", caption)
            self.assertEqual(caption.count(self.card["action"]), len(posts))
            self.assertEqual(caption.count("Источник · "), len(posts))
            self.assertNotIn("в комментариях", digest.digest_caption(day, posts, details=False))
            self.assertNotIn("в комментариях", digest.digest_caption(self.day, posts))
        old = dict(china, text="Проверьте шов.\n\nОставьте заявку в боте.")
        old.pop("instagram")
        caption = digest.digest_caption(day, [old])
        self.assertIn("«КИТАЙ»", caption)
        self.assertNotIn("«+»", caption)
        self.assertNotIn("боте", caption)

    def test_invitation_never_excludes_a_source_or_overruns_limit(self):
        day = date(2026, 12, 21)
        post = dict(self.post, instagram=self.card, source="длинный источник " * 7)
        caption = digest.digest_caption(day, [post] * 10)
        self.assertLessEqual(len(caption), 2200)
        self.assertEqual(caption.count("Источник · "), 10)
        self.assertEqual(caption.count("«РАЗБОР»"), 1)
        bare = digest.digest_caption(day, [post], details=False)
        post["source"] += "ю" * (2200 - len(bare) - 1)
        self.assertEqual(digest.digest_caption(day, [post]), digest.digest_caption(day, [post], details=False))

    def offer_post(self, word="БЛОГЕР"):
        return dict(self.post, created_at="2026-12-22T16:00:00+03:00",
                    instagram=dict(self.card, offer="В Jupiter проверим аудиторию и подберём авторов с ценами.",
                                   keyword=word))

    def test_keyword_matches_caption_and_survives_full_digest(self):
        import instagram_private_replies as dm
        day = date(2026, 12, 22)
        posts = [self.offer_post(w) for w in
                 "СВЕРКА КАБЕЛЬ БЛОГЕР КИТАЙ СКИДКА РАЗМЕР ЗАПАС КЛИК ФОТО РАСЧЁТ".split()]
        caption = digest.digest_caption(day, posts)
        self.assertLessEqual(len(caption), 2200)
        self.assertEqual(caption.count("Источник · "), len(posts))
        self.assertEqual(caption.count("в комментариях"), len(posts))
        words = dm.invitation_words(dict(caption=caption, media_product_type="FEED"), dm.templates())
        for post in posts:
            slide = digest.instagram_card.draft(post)
            self.assertEqual(caption.count(slide.invitation), 1)
            self.assertEqual(words[dm.fold(slide.keyword)], slide.keyword)
        one = digest.digest_caption(day, [posts[2], posts[2]])
        self.assertEqual(one.count("«БЛОГЕР»"), 1)
        self.assertNotIn("«РАЗБОР»", one)
        self.assertIn(posts[2]["instagram"]["offer"], one)

    def test_new_slides_need_a_valid_offer_and_reply(self):
        for invalid in [dict(keyword="БЛОГЕРЫЫ"), dict(keyword="2"), dict(offer=""), dict(keyword=None),
                        dict(offer="В Jupiter напишите в комментариях"), dict(offer="Jupiter 100%"),
                        dict(offer="Jupiter " + "А"*128), dict(offer="В Jupiter https://test")]:
            post = self.offer_post()
            post["instagram"].update(invalid)
            self.assertIsNone(digest.instagram_card.draft(post))
        post = self.offer_post()
        post["instagram"] = dict(self.card)
        self.assertEqual(list(digest.prepared_covers([post])), [(post, None, True)])

    def test_offer_replaces_square_too_and_never_silently_disappears(self):
        item = self.offer_post()
        portrait = jpeg_header(1080, 1350)
        with (patch.object(digest, "cover", return_value=jpeg_header(1080, 1080)),
              patch.object(digest.instagram_card, "render", side_effect=[portrait, ValueError()])):
            self.assertEqual(list(digest.prepared_covers([item, item])),
                             [(item, portrait, False), (item, None, True)])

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
