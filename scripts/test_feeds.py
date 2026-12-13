import json
import tempfile
import unittest
from pathlib import Path

import parse_feeds as rss


class FeedsTest(unittest.TestCase):
    def test_isolated_failures_and_recovery(self):
        xml = b"<rss><channel><item><title>X</title><link>https://example.org/a</link></item></channel></rss>"
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            self.assertTrue(rss.refresh(root, lambda url: xml))
            def read():
                return json.loads((root / "latest.json").read_text())["feeds"]
            old = read()["Retail.ru"]["last_success_at"]
            self.assertTrue(rss.refresh(root, lambda url: b"<rss/>" if "retail" in url else xml))
            self.assertTrue(read()["Oborot.ru"]["ok"])
            self.assertFalse(read()["Retail.ru"]["ok"])
            self.assertEqual(read()["Retail.ru"]["last_success_at"], old)
            self.assertEqual(read()["Retail.ru"]["items"], [])
            self.assertEqual((root / "retail.xml").read_bytes(), xml)
            self.assertFalse(rss.refresh(root, lambda url: b"bad"))
            self.assertTrue(rss.refresh(root, lambda url: xml))
