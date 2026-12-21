"""Быстрые проверки подготовки текста и сравнения звука без загрузки модели."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from check_voice import VOICE_SAMPLES, voice_similarity
from voiceover import RATE, STRESSED_WORDS, render_voiceover, spoken_form, validate_voiceover


class VoiceTest(unittest.TestCase):
    def test_accounting_and_amounts(self):
        samples = {
            "В акте. В АКТЕ!": "В а́кте. В А́кте!",
            "Двести сорок. Тысяча двести.": "Две́сти со́рок. Тысяча две́сти.",
            "В акте́. Двести́.": "В а́кте. Две́сти.",
            "Акты, акта, актов": "А́кты, а́кта, а́ктов",
            "За места, нет места": "За места́, нет места",
            "В контакте, характеристики": "В контакте, характеристики",
            "Худи и печать на шопера́х": "Ху́ди и печать на шо́перах",
            "Ху́ди, приёмка, пятьдесят": "Ху́ди, приёмка, пидеся́т",
        }
        for plain, expected in samples.items():
            with self.subTest(plain=plain):
                self.assertEqual(spoken_form(plain), expected)
                self.assertEqual(spoken_form(expected), expected)
        for word in STRESSED_WORDS:
            self.assertEqual(word.count("\u0301"), 1)
            self.assertEqual(spoken_form(word.replace("\u0301", "")), word)

    def test_choose_imperative_or_future_before_synthesis(self):
        for text in ("Попроси́те счёт.", "Если вы попро́сите счёт, его пришлют.",
                     "Запроси́те смету.", "Когда запро́сите смету?", "Переспросите ещё раз."):
            with self.subTest(text=text):
                validate_voiceover({"id": "test", "voiceover": [{"at": 0.1, "text": text}]}, 5)
                self.assertEqual(spoken_form(text), text)
        for text in ("Попросите счёт.", "До оплаты ПОПРОСИТЕ счёт.", "Запросите обе цены.",
                     "По́просите.", "Попро́си́те."):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, "фраза 1.*ударение"):
                validate_voiceover({"id": "test", "voiceover": [{"at": 0.1, "text": text}]}, 5)

    def test_subtitles_keep_spelling_and_amounts(self):
        script = {"id": "test", "voiceover": [
            {"at": 0.1, "text": "Попроси́те счёт. В а́кте двести."},
            {"at": 1.5, "text": "Пятьдесят рублей.", "caption": "50 ₽."},
        ]}
        with patch("voiceover.load_voice") as load, tempfile.TemporaryDirectory() as tmp:
            load.return_value.speak.return_value = np.ones(RATE // 2, dtype=np.float32)
            _, subtitles = render_voiceover(script, 4, Path(tmp))
            text = subtitles.read_text(encoding="utf-8")
        self.assertIn("Попросите счёт. В акте двести.", text)
        self.assertIn("50 ₽.", text)
        self.assertNotIn("\u0301", text)
        self.assertNotIn("пидеся", text.lower())

    def test_reference_is_insensitive_to_gain_but_detects_different_timing(self):
        for _, _, offset, reference in VOICE_SAMPLES:
            start = round(offset * RATE / 1000)
            frames = np.repeat(reference, RATE // 50)
            signal = np.pad(frames, (start, 0))
            self.assertGreater(voice_similarity(signal * 0.4, offset, reference), 0.99)
            self.assertLess(voice_similarity(signal[::-1], offset, reference), 0.90)
            self.assertEqual(voice_similarity(signal[:start], offset, reference), 0)
            self.assertEqual(voice_similarity(signal * 0, offset, reference), 0)


if __name__ == "__main__":
    unittest.main()
