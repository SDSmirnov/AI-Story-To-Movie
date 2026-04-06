"""Who sits down in the open sits on the ground, back to the rock; who lies behind a landmark is behind it."""
import unittest
from dataclasses import replace
from types import SimpleNamespace

from lib.studio.geometry.blocking.mannequins import _part_at, _part_z
from lib.studio.geometry.blocking.people_lines import _stance
from lib.studio.geometry.blocking.sketch_specs import _chairs
from lib.studio.geometry.positions.positions import HEAD_Z, SEAT_M, Pose, off_seat, resolve
from tests.support import placement_actor as actor, placement_panel as panel

CANYON = {'room_m': [40, 100], 'zones': [], 'objects': [
    {'id': 'canyon-ground', 'x': 0.5, 'y': 0.5, 'width_x': 1, 'depth_y': 1, 'height_m': 0.05, 'category': 'patch'},
    {'id': 'big-boulders', 'x': 0.5, 'y': 0.7, 'width_x': 0.15, 'depth_y': 0.03, 'height_m': 2, 'placement': 'floor'},
    {'id': 'dining-table', 'x': 0.2, 'y': 0.2, 'width_x': 0.05, 'depth_y': 0.01, 'height_m': 0.75, 'placement': 'floor'}]}


def pose(anchor, position, gaze=None, posture='seated', relation='at', words='', **fields):
    who = {**actor('Ned', anchor, relation, posture=posture), 'position': position, 'gaze_target': gaze, 'pose': words or posture, **fields}
    return resolve(panel(who), CANYON)['Ned']


def chairs(p):
    return _chairs(SimpleNamespace(poses={'Ned': p}, hidden=(), anchors=CANYON, room_m=CANYON['room_m']))


class GroundSitterTests(unittest.TestCase):
    def test_slumped_against_a_rock_is_on_the_ground_with_the_back_to_it(self):
        ned = pose('big-boulders', 'at [big-boulders], slumped against it', words='seated')
        self.assertTrue(ned.low)
        self.assertAlmostEqual(ned.head_z, HEAD_Z['seated'] - SEAT_M)
        self.assertEqual(chairs(ned), [])
        self.assertEqual(_stance(ned), 'seated on the ground')
        self.assertEqual(round(ned.facing_deg) % 360, 0 if ned.y < 0.7 else 180)

    def test_a_look_through_the_rock_does_not_turn_the_body_into_it(self):
        ned = pose('big-boulders', 'seated against [big-boulders]')
        looking = pose('big-boulders', 'seated against [big-boulders]', gaze='toward [big-boulders]')
        self.assertEqual(round(looking.facing_deg), round(ned.facing_deg))

    def test_beside_a_sitter_against_the_same_rock_is_on_the_ground_too(self):
        ned = {**actor('Ned', 'big-boulders', 'at', posture='seated'), 'position': 'slumped against [big-boulders]'}
        munny = {**actor('Munny', target='Ned', relation='left-of', posture='seated', distance=1),
                 'position': 'seated against [big-boulders] beside Ned'}
        men = resolve(panel(ned, munny), CANYON)
        self.assertTrue(men['Munny'].low)
        self.assertLessEqual(abs(men['Munny'].facing_deg - men['Ned'].facing_deg), 60.1)  # turned to Ned, back to the rock

    def test_in_lotus_or_seated_on_the_open_ground_no_chair_is_drawn(self):
        for words in ('seated in lotus, hands on knees', 'seated on [canyon-ground] beside the suitcase',
                      'seated on gravel, torso twisted', 'seated low on gravel, legs settling into lotus', 'seated on the baked earth'):
            ned = pose('canyon-ground', 'at [canyon-ground]', words=words)
            self.assertTrue(ned.low, words)
            self.assertEqual(chairs(ned), [], words)

    def test_seated_at_a_table_on_the_ground_keeps_the_chair(self):
        for words in ('seated at table on [canyon-ground]', 'seated in chair on [canyon-ground]', 'seated, a lotus in her hand',
                      'seated upright, feet flat on floor'):
            self.assertFalse(pose('canyon-ground', 'at [canyon-ground]', words=words).low, words)

    def test_sits_on_wins_over_the_words(self):
        low = pose('canyon-ground', 'at [canyon-ground]', words='seated on baked clay', sits_on='ground')
        self.assertTrue(low.low)
        self.assertEqual(chairs(low), [])
        seat = pose('canyon-ground', 'at [canyon-ground]', words='seated on the ground floor terrace', sits_on='seat')
        self.assertFalse(seat.low)
        self.assertEqual(len(chairs(seat)), 1)
        self.assertFalse(pose('canyon-ground', 'at [canyon-ground]', posture='standing', words='standing', sits_on='ground').low)
        rock = next(o['id'] for o in CANYON['objects'] if 'boulder' in o['id'] or 'rock' in o['id'])
        by_rock = {'anchor': rock, 'position': f'by [{rock}]', 'relation': 'beside'}
        self.assertEqual([pose(**by_rock, sits_on=s).low for s in ('', 'ground', 'seat')], [True, True, False])

    def test_on_the_ground_but_placed_on_a_seat_is_named(self):
        room = {**CANYON, 'objects': [*CANYON['objects'], {'id': 'camp-chair', 'category': 'chair', 'x': .5, 'y': .2}]}
        ned = {**actor('Ned', 'camp-chair', 'on', posture='seated'), 'sits_on': 'ground'}
        self.assertEqual(off_seat(ned, room), 'camp-chair')
        self.assertEqual(off_seat({**ned, 'sits_on': 'seat'}, room), '')
        self.assertEqual(off_seat({**actor('Ned', 'camp-chair', 'beside', posture='seated'), 'sits_on': 'ground'}, room), '')

    def test_at_a_table_a_chair_is_drawn_and_on_the_ground_none(self):
        at_table = pose('dining-table', 'seated at [dining-table]')
        self.assertFalse(at_table.low)
        self.assertEqual(len(chairs(at_table)), 1)
        self.assertEqual(chairs(replace(at_table, animal=(0.1, 0.3, 0.2))), [])  # Prize-v3 S1P4: a chair under the squirrel
        self.assertTrue(pose('canyon-ground', 'cross-legged at [canyon-ground]').low)


class LyingFeetTests(unittest.TestCase):
    def test_a_shot_of_a_lying_persons_feet_is_at_the_feet_end(self):
        lying = Pose(0.5, 0.5, 0, 'lying', None, 'placement')  # the head toward the entrance
        self.assertEqual(_part_at('FEET', lying, (40, 100)), (20.0, 51.5))
        self.assertGreater(_part_z('FEET', lying), _part_z('FEET', replace(lying, posture='standing')))
        self.assertEqual(_part_at('HANDS', lying, (40, 100)), (20.0, 50.0))
        self.assertEqual(_part_at('FEET', replace(lying, posture='standing'), (40, 100)), (20.0, 50.0))


class LandmarkTests(unittest.TestCase):
    def test_on_the_ground_behind_a_landmark_is_behind_it(self):
        davey = pose('canyon-ground', 'at [canyon-ground], lying prone behind [big-boulders]', posture='lying')
        self.assertEqual(davey.anchor, 'big-boulders')
        self.assertGreater(abs(davey.y - 0.5) * 100, 15)

    def test_toward_a_landmark_is_not_at_it(self):
        davey = pose('canyon-ground', 'at [canyon-ground], crawling toward [big-boulders]', posture='crawling')
        self.assertEqual((davey.anchor, davey.y), ('canyon-ground', 0.5))
