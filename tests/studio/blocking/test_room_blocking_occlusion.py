"""Room blocking occlusion behavior."""
import unittest
from types import SimpleNamespace
from lib.studio.geometry.blocking.blocking import Camera
from lib.studio.geometry.blocking.panel_checks import _over_face, _screened
from lib.studio.geometry.positions.positions import Pose
from lib.studio.geometry.positions.room_solids import solid_parts
from lib.studio.geometry.blocking.lens_clearance import _free_lens, _hides, _parts


ROOM = [6.0, 6.0]


SOFA = {'room_m': ROOM, 'room_height_m': 2.7, 'objects': [
    {'id': 'couch', 'label': 'Sofa', 'placement': 'floor', 'x': 0.5, 'y': 0.5, 'z': 0.0, 'width_x': 1 / 3,
     'depth_y': 0.15, 'height_m': 0.8}], 'zones': []}


class FurnitureHidesTests(unittest.TestCase):
    def test_a_lens_that_sees_its_subject_only_through_the_couch_moves(self):
        pos, head = (3.0, 1.0, 1.0), (3.0, 4.0, 0.35)  # a man lying on the floor behind the couch
        opaque = solid_parts(SOFA, ROOM, glass=False)
        self.assertTrue(_hides(pos, head, opaque))
        moved = _free_lens(pos, head, {}, ROOM, SOFA)
        self.assertNotEqual(moved, pos)
        self.assertFalse(_hides(moved, head, opaque))

    def test_an_aim_that_is_no_subject_keeps_the_lens(self):
        self.assertEqual(_free_lens((3.0, 1.0, 1.0), (3.0, 4.0, 0.35), {}, ROOM, SOFA, sees=False), (3.0, 1.0, 1.0))


class ScreenedTests(unittest.TestCase):
    """Prize-v2 S3P9, S5P6, S6P9: the man a shot is about was behind a bush, an altar, a tombstone, and nothing said so."""

    def behind(self, category, height, posture='standing', width=0.2, depth=0.1):
        thing = {'id': 'thing', 'label': 'thing', 'category': category, 'placement': 'floor', 'x': 0.5, 'y': 0.5,
                 'width_x': width, 'depth_y': depth, 'height_m': height}
        blocking = SimpleNamespace(  # aimed beside him: what is on the aim is struck
            anchors={'room_m': [10, 20], 'room_height_m': 12, 'objects': [thing], 'zones': []}, room_m=(10, 20), hidden=set(),
            poses={'Raeder': Pose(0.5, 0.8, 0, posture, None, 'placement')}, camera=Camera((5, 2, 1.6), (9, 16, 1.2), 90, 60))
        return _screened(blocking, 'Raeder')

    def test_a_tombstone_or_a_bush_hides_him_a_low_table_or_a_tree_does_not(self):
        self.assertEqual(self.behind('generic', 2.2), ['thing'])
        self.assertEqual(self.behind('hedge', 2.2, width=0.25, depth=0.2), ['thing'])
        self.assertEqual(self.behind('table', 0.8), [])
        self.assertEqual(self.behind('tree', 8), [])
        self.assertEqual(self.behind('table', 1.0, 'lying'), ['thing'])

    def test_a_lying_chest_is_along_the_body_not_under_the_floor(self):
        rock = {'id': 'rock', 'label': 'rock', 'placement': 'floor', 'x': 0.5, 'y': 0.5, 'width_x': 0.3, 'depth_y': 0.02,
                'height_m': 1.0}
        low = Pose(0.5, 0.515, 0, 'lying', None, 'placement')  # the line to a point under him dives under the rock
        shot = SimpleNamespace(anchors={'room_m': [10, 100], 'room_height_m': 12, 'objects': [rock], 'zones': []},
                               room_m=(10, 100), hidden=set(), poses={'Davey': low}, camera=Camera((4, 5, 1.6), (9, 90, 1.2), 90, 60))
        self.assertEqual(_screened(shot, 'Davey'), ['rock'])


class OverFaceTests(unittest.TestCase):
    def over(self, aside, ots=None):
        shot = SimpleNamespace(room_m=(10, 10), hidden=set(), ots=ots, camera=Camera((5, 2, 1.6), (5, 8, 1.6), 60, 40), poses={
            'Ann': Pose(0.5, 0.8, 0, 'standing', None, 'placement'),
            'Max': Pose(0.5 + aside / 10, 0.5, 180, 'standing', None, 'placement')})
        return _over_face(shot, 'Ann')

    def test_someone_over_one_eye_is_a_blocker_over_the_edge_of_a_cheek_is_not(self):
        self.assertEqual(self.over(0.0), ['Max'])
        self.assertEqual(self.over(0.095), ['Max'])
        self.assertEqual(self.over(-0.095), ['Max'])
        self.assertEqual(self.over(0.13), [])

    def test_the_partner_of_an_over_the_shoulder_is_one_too(self):
        self.assertEqual(self.over(0.095, ots='Max'), ['Max'])


class GroundSitterBodyTests(unittest.TestCase):
    def test_the_body_a_lens_avoids_sits_as_low_as_the_drawn_one(self):
        ground = Pose(0.5, 0.5, 0, 'seated', None, 'placement', low=1.0)
        head = ground.head_z
        for proxy in (True, False):
            torso_top = max(hi[2] for lo, hi, tris in _parts(ground, (6.0, 6.0), proxy)[:2])
            self.assertLess(torso_top, head, proxy)
