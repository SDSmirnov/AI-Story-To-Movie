"""'At [field], 35 m in front of [boulder]' is that far from the boulder, on the field."""
import math
import unittest

from lib.studio.geometry.positions.positions import resolve
from tests.support import placement_actor as actor, placement_panel as panel

FIELD = {'room_m': [50, 100], 'room_height_m': 12, 'zones': [], 'objects': [
    {'id': 'open-field', 'x': 0.5, 'y': 0.6, 'width_x': 1.0, 'depth_y': 0.8, 'height_m': 0.05, 'category': 'patch'},
    {'id': 'granite-boulder', 'x': 0.5, 'y': 0.15, 'width_x': 0.05, 'depth_y': 0.025, 'height_m': 2.1,
     'facing_degrees_y': 0}]}  # its front looks away from the field


class LandmarkDistanceTests(unittest.TestCase):
    def at(self, position):
        men = resolve(panel(actor('Soldiers', 'open-field', position=position)), FIELD)
        return men['Soldiers'].metres((50, 100))

    def test_a_stated_distance_is_kept_on_the_stated_ground(self):
        for metres, unit in ((35, 'm'), (12.5, 'm'), (20, 'metres')):
            x, y = self.at(f'at [open-field], {metres} {unit} in front of [granite-boulder]')
            self.assertGreater(y, 20, metres)
            self.assertAlmostEqual(math.dist((x, y), (25, 15)), metres, delta=2)

    def test_no_distance_stands_at_the_landmark(self):
        self.assertLess(math.dist(self.at('at [open-field], behind [granite-boulder]'), (25, 15)), 3)
