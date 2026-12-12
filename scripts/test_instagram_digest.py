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


if __name__ == "__main__":
    unittest.main()
