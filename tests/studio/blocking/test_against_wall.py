"""`against-wall`: back to the room's wall nearest an anchor, on the free stretch of it beside that anchor."""
import unittest

from lib.studio.geometry.blocking.people_lines import _stance
from lib.studio.geometry.positions.positions import resolve
from tests.support import placement_actor as actor, placement_panel as panel

ROOM = {'room_m': [5, 6], 'indoor': True, 'zones': [{'id': 'door-zone', 'x': 0.5, 'y': 0.15}], 'objects': [
    {'id': 'entrance-door', 'category': 'door', 'x': 0.5, 'y': 0.0, 'width_x': 0.2, 'depth_y': 0.02},
    {'id': 'desk', 'category': 'table', 'x': 0.08, 'y': 0.5, 'width_x': 0.16, 'depth_y': 0.2, 'height_m': 0.75, 'placement': 'floor'},
    {'id': 'cabinet', 'category': 'cabinet', 'x': 0.05, 'y': 0.3, 'width_x': 0.1, 'depth_y': 0.1, 'height_m': 1.3, 'placement': 'floor'},
    {'id': 'pinboard', 'category': 'panel', 'x': 0.995, 'y': 0.5, 'width_x': 0.01, 'depth_y': 0.2, 'placement': 'wall'}]}


def at(anchor, posture='seated', gaze='', room=ROOM, **kw):
    return resolve(panel(actor('Ned', anchor, 'against-wall', posture=posture, pose=posture, gaze=gaze, **kw)), room)['Ned']


class AgainstWallTests(unittest.TestCase):
    def test_slumped_by_a_desk_is_on_the_floor_past_its_free_side(self):
        ned = at('desk')
        x, y = ned.metres(ROOM['room_m'])
        self.assertLess(x, 0.4)
        self.assertGreater(y, 3.6)  # the cabinet stands on the other side
        self.assertLess(y, 4.5)
        self.assertEqual((ned.low, ned.walled, round(ned.facing_deg)), (True, True, 90))
        self.assertEqual(_stance(ned), 'seated on the ground, back against the wall')

    def test_under_a_thing_that_hangs_is_right_there(self):
        x, y = at('pinboard').metres(ROOM['room_m'])
        self.assertGreater(x, 4.6)
        self.assertAlmostEqual(y, 3.0)

    def test_by_a_door_is_beside_it_not_in_it(self):
        x, y = at('entrance-door', 'standing').metres(ROOM['room_m'])
        self.assertLess(y, 0.4)
        self.assertGreaterEqual(abs(x - 2.5), 0.8)

    def test_a_distance_longer_than_the_wall_ends_at_its_far_end_not_in_the_door(self):
        for metres, off in ((1.5, 1.5), (9, 2.0)):
            x, _ = at('entrance-door', 'standing', distance=metres).metres(ROOM['room_m'])
            self.assertAlmostEqual(abs(x - 2.5), off, delta=0.35)

    def test_two_by_one_anchor_have_a_spot_each(self):
        both = resolve(panel(*(actor(n, 'pinboard', 'against-wall', posture='standing') for n in ('Ned', 'Will'))), ROOM)
        ned, will = (both[n].metres(ROOM['room_m']) for n in ('Ned', 'Will'))
        self.assertGreaterEqual(abs(ned[1] - will[1]), 0.45)
        self.assertAlmostEqual(ned[0], will[0])

    def test_the_second_by_one_desk_keeps_to_the_wall(self):
        both = resolve(panel(*(actor(n, 'desk', 'against-wall', posture='standing') for n in ('Ned', 'Will'))), ROOM)
        self.assertEqual([round(both[n].metres(ROOM['room_m'])[0], 1) for n in ('Ned', 'Will')], [0.3, 0.3])

    def test_a_sitter_leaves_room_for_the_legs(self):
        crate = {'id': 'crate', 'category': 'crate', 'x': 0.82, 'y': 0.5, 'width_x': 0.08, 'depth_y': 0.1, 'height_m': 0.6, 'placement': 'floor'}
        room = {**ROOM, 'objects': [*ROOM['objects'], crate]}
        standing, seated = (at('pinboard', posture, room=room).metres(room['room_m'])[1] for posture in ('standing', 'seated'))
        self.assertAlmostEqual(standing, 3.0)
        self.assertGreater(abs(seated - 3.0), 0.4)

    def test_a_thing_flush_with_one_wall_in_a_corner_is_on_that_wall(self):
        chart = {'id': 'chart', 'category': 'panel', 'x': 0.005, 'y': 0.96, 'width_x': 0.01, 'depth_y': 0.1, 'placement': 'wall'}
        self.assertEqual(round(at('chart', room={**ROOM, 'objects': [*ROOM['objects'], chart]}).facing_deg), 90)

    def test_by_a_person_not_a_wall_is_beside_them(self):
        def ned(relation):
            return resolve(panel(actor('Ann', 'door-zone'), actor('Ned', '', relation, target='Ann')), ROOM)['Ned']
        self.assertEqual(ned('against-wall').metres(ROOM['room_m']), ned('beside').metres(ROOM['room_m']))

    def test_on_their_feet_the_back_stays_to_the_wall_and_the_head_turns(self):
        ned = at('pinboard', 'standing', gaze='[entrance-door]')
        self.assertEqual(round(ned.body_deg), 270)
        self.assertNotEqual(round(ned.facing_deg), 270)

    def test_on_a_chair_by_the_wall_is_not_low(self):
        who = {**actor('Ned', 'desk', 'against-wall', posture='seated', pose='seated'), 'sits_on': 'seat'}
        self.assertFalse(resolve(panel(who), ROOM)['Ned'].low)

    def test_lying_by_a_wall_is_along_it(self):
        self.assertEqual(round(at('desk', 'lying').axis_deg) % 180, 0)

    def test_outdoors_the_anchor_is_the_wall(self):
        street = {'room_m': [20, 40], 'zones': [], 'objects': [
            {'id': 'right-facade-01', 'category': 'facade', 'x': 0.95, 'y': 0.5, 'width_x': 0.1, 'depth_y': 0.3, 'height_m': 9}]}
        ned = at('right-facade-01', room=street)
        x, y = ned.metres(street['room_m'])
        self.assertTrue(17.4 < x < 18)
        self.assertAlmostEqual(y, 20)
        self.assertEqual(round(ned.facing_deg), 270)
        mid = resolve(panel(actor('Ned', 'mid', 'against-wall')), {**street, 'zones': [{'id': 'mid', 'x': 0.5, 'y': 0.5}]})['Ned']
        self.assertEqual((mid.metres(street['room_m']), mid.walled), ((10, 20), False))  # open ground has no wall
