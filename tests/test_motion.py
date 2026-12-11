#!/usr/bin/env python3
"""The speed arithmetic moves share. Run with: python -m unittest discover tests"""
import math
import unittest

from project import motion


class SpeedArithmetic(unittest.TestCase):
    def test_no_speed_plays_its_span(self):
        self.assertAlmostEqual(motion.timeline_seconds(None, 2.0, 6.0), 4.0)

    def test_twice_as_fast_plays_in_half(self):
        self.assertAlmostEqual(motion.timeline_seconds([{"at": 0, "value": 2.0, "curve": "hold"}], 2.0, 6.0), 2.0)

    def test_a_linear_ramp_from_1_to_2_over_one_second(self):
        """∫ ds / (1 + s) over 0..1 is ln 2."""
        keys = [{"at": 0.0, "value": 1.0}, {"at": 1.0, "value": 2.0, "curve": "linear"}]
        self.assertAlmostEqual(motion.timeline_seconds(keys, 0.0, 1.0), math.log(2), places=6)

    def test_before_the_first_point_and_after_the_last_hold_their_values(self):
        keys = [{"at": 1.0, "value": 2.0}, {"at": 2.0, "value": 0.5, "curve": "hold"}]
        # 0..1 at 2x, 1..2 held at 2x (a hold keeps the value until the next point), 2..3 at 0.5x
        self.assertAlmostEqual(motion.timeline_seconds(keys, 0.0, 3.0), 0.5 + 0.5 + 2.0)

    def test_a_ramp_near_the_clip_s_start_still_begins_at_normal_speed(self):
        keys = motion.speed_keys({"speed": 3.0, "from": 0.1, "to": 1.0})
        self.assertEqual(keys[0], {"at": 0.0, "value": 1.0})
        self.assertAlmostEqual(motion.timeline_seconds(keys, 0.0, 0.05), 0.05 * math.log(2), places=4)   # easing from 1x, not 3x

    def test_source_after_inverts_timeline_seconds(self):
        keys = [{"at": 0.0, "value": 1.0}, {"at": 1.0, "value": 2.0, "curve": "linear"}, {"at": 3.0, "value": 2.0}]
        for t in (0.0, 0.3, 1.7, 2.5):
            self.assertAlmostEqual(motion.timeline_seconds(keys, 0.0, motion.source_after(keys, 0.0, t)), t, places=6)


if __name__ == "__main__":
    unittest.main()
