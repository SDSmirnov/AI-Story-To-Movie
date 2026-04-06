"""Shapes blocks lens behavior."""
import unittest
from lib.studio.geometry.render3d.lens_lines import blocks_lens


class CarStrikeTests(unittest.TestCase):
    def test_the_riders_car_is_never_struck_past_the_lens_space(self):
        cab = {'id': 'lost-cab-exterior', 'category': 'vehicle', 'center_m': [10.8, 12.78, 0.75],
               'size_m': [1.8, 4.5, 1.5], 'yaw_degrees': 0.0}
        self.assertFalse(blocks_lens(cab, (9.59, 10.69, 1.4), (10.84, 12.62, 1.1), reach=1.3))
        self.assertTrue(blocks_lens(cab, (10.8, 12.0, 1.0), (10.8, 15.0, 1.0)))  # a lens in its body

    def test_nor_is_the_ridden_motorcycle(self):
        bike = {'id': 'bike-joe', 'category': 'motorcycle', 'center_m': [34.0, 20.2, 0.6], 'size_m': [0.8, 2.1, 1.1],
                'yaw_degrees': 180.0}
        self.assertFalse(blocks_lens(bike, (33.7, 17.0, 0.9), (34.0, 28.0, 1.35), reach=2.2))
