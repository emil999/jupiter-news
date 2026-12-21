import unittest
from unittest.mock import patch

import numpy as np
from check_export import check_mix, match


class ExportTest(unittest.TestCase):
    def test_mix_is_aligned(self):
        track = np.random.default_rng(42).standard_normal(4096)
        delayed = np.pad(track, (125, 75)) * .4
        self.assertAlmostEqual(match(track, delayed, 100), 1.)

    def test_reject_only_one_stale_line_in_an_otherwise_matching_movie(self):
        rng = np.random.default_rng(42)
        voice = rng.standard_normal(48000)
        mix = voice * .75
        timings = [(0.1, 0.9), (1.1, 1.9), (2.1, 2.9)]
        with patch("check_export.pcm", side_effect=[voice, mix]):
            check_mix("movie.mp4", "voice.wav", timings)
        mix[17600:30400] = rng.standard_normal(12800)
        with patch("check_export.pcm", side_effect=[voice, mix]), self.assertRaisesRegex(ValueError, "Фраза 2"):
            check_mix("movie.mp4", "voice.wav", timings)

    def test_other_audio_silence_and_excess_delay(self):
        rng = np.random.default_rng(42)
        track = rng.standard_normal(4096)
        self.assertLess(match(track, rng.standard_normal(4296), 100), .8)
        self.assertEqual(match(track, np.zeros(4296), 100), 0.)
        self.assertLess(match(track, np.pad(track, (300, 0))[:4296], 100), .8)
