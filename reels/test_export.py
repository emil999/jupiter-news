import unittest

import numpy as np
from check_export import match


class ExportTest(unittest.TestCase):
    def test_mix_is_aligned(self):
        track = np.random.default_rng(42).standard_normal(4096)
        delayed = np.pad(track, (125, 75)) * .4
        self.assertAlmostEqual(match(track, delayed, 100), 1.)

    def test_other_audio_silence_and_excess_delay(self):
        rng = np.random.default_rng(42)
        track = rng.standard_normal(4096)
        self.assertLess(match(track, rng.standard_normal(4296), 100), .8)
        self.assertEqual(match(track, np.zeros(4296), 100), 0.)
        self.assertLess(match(track, np.pad(track, (300, 0))[:4296], 100), .8)
