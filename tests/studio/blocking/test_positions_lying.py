"""Positions lying behavior."""
import unittest
from lib.studio.geometry.blocking.people_lines import lying_line
from lib.studio.geometry.blocking.room_blocking import panel_blocking
from lib.studio.geometry.positions.positions import keep_bodies, resolve
from lib.studio.geometry.blocking.mannequins import _face_up, _mannequin
from tests.support import placement_actor as actor, placement_panel as panel


PARK = {'room_m': [14, 13], 'objects': [], 'zones': [{'id': 'path', 'x': 0.43, 'y': 0.15}]}


class LyingTests(unittest.TestCase):
    def test_a_couple_lying_face_to_face_lies_side_by_side(self):
        """S4P9: Martin and Eva on a beach blanket, each lying 'facing' the other, were laid head to head, legs apart."""
        poses = resolve(panel(actor('Martin', 'path', gaze='Eva', posture='lying'),
                              actor('Eva', relation='right-of', target='Martin', distance=0.4, gaze='Martin',
                                    posture='lying'), ref='Park-View-Primary'), PARK)
        m, e = poses['Martin'], poses['Eva']
        self.assertEqual((round(m.facing_deg), round(e.facing_deg)), (90, 270))  # the faces turn to each other
        self.assertEqual((m.axis_deg, e.axis_deg), (180, 180))  # the bodies lie parallel, across the line between
        man = _mannequin('Martin', m, poses, PARK['room_m'])
        self.assertAlmostEqual(abs(man['yaw_pitch'][0] - man['body_yaw']) % 360, 90)  # the head turned to her

    def test_a_couple_lying_looking_at_the_sky_lies_side_by_side(self):
        """S4P1-P3: both on their backs gazing at the night sky were still laid head to head, legs apart."""
        poses = resolve(panel(actor('Martin', 'path', gaze='night sky', posture='lying'),
                              actor('Eva', relation='right-of', target='Martin', distance=0.4, gaze='night sky',
                                    posture='lying'), ref='Park-View-Primary'), PARK)
        m, e = poses['Martin'], poses['Eva']
        self.assertEqual(m.axis_deg, e.axis_deg)  # parallel
        self.assertEqual((m.facing_deg, e.facing_deg), (m.axis_deg, e.axis_deg))  # the head along the body

    def test_one_on_the_back_alone_looks_at_the_sky(self):
        def face_up(pose):
            man = {**actor('Raeder', 'path', posture='lying'), 'pose': pose}
            return _face_up(resolve(panel(man, ref='Park-View-Primary'), PARK)['Raeder'])
        self.assertTrue(face_up('lying flat on his back among the shrubs'))
        self.assertTrue(face_up('on his back, arms flung'))
        self.assertFalse(face_up('lying among the shrubs with head lifted'))
        self.assertFalse(face_up('lying on his stomach, a hand on his back'))

    def test_one_lying_alone_keeps_the_body_along_the_facing(self):
        pose = resolve(panel(actor('Eva', 'path', posture='lying'), ref='Park-View-Primary'), PARK)['Eva']
        self.assertIsNone(pose.body_deg)
        self.assertEqual(pose.axis_deg, pose.facing_deg)


SHORE = {'room_m': [18, 26], 'objects': [], 'zones': [{'id': 'clearing', 'x': 0.5, 'y': 0.25}, {'id': 'far-end', 'x': 0.5, 'y': 0.9}]}
REFS = {'Shore-View-Primary': {'type': 'Outdoor', 'anchor_points': SHORE}}


def down(pose='lying on back, arms sprawled at sides', gaze=None, zone='clearing'):
    return {**actor('Josh', zone, gaze=gaze, posture='lying'), 'pose': pose}


def at_hand(name, side):
    man = actor(name, relation='beside', target='Josh', distance=1.5, gaze='Josh')
    return {**man, 'position': f"at [clearing], on Josh's {side}, 1.5 m from Josh"}


class LyingSidesTests(unittest.TestCase):
    """Oldie S2-S3: the brute at the right hand of a man on his back, the bearded one at his left."""

    def shot(self, *actors):
        return panel(*actors, ref='Shore-View-Primary')

    def test_the_right_hand_of_one_on_the_back_is_the_other_way_round(self):
        def brute_x(pose):
            poses = resolve(self.shot(down(pose), at_hand('Brute', 'right')), SHORE)
            self.assertEqual(poses['Josh'].axis_deg, 180)  # the head end toward the far wall
            return poses['Brute'].x - poses['Josh'].x
        self.assertLess(brute_x('lying on back'), 0)
        self.assertGreater(brute_x('lying on his stomach'), 0)

    def test_a_turned_head_does_not_turn_the_body(self):
        beard = at_hand('Beard', 'left')
        aside = 'lying on back, head turned sideways away from Beard'
        shots = [self.shot(down(), beard), self.shot(down(aside), beard)]
        keep_bodies([{'scene_id': 2, 'panels': shots}], REFS.get)
        self.assertEqual([resolve(s, SHORE)['Josh'].axis_deg for s in shots], [180, 180])

    def test_who_got_up_or_lies_elsewhere_lies_anew(self):
        for between in (actor('Josh', 'clearing'), down(zone='far-end')):
            shots = [self.shot(down()), self.shot(between), self.shot(down())]
            keep_bodies([{'scene_id': 2, 'panels': shots}], REFS.get)
            self.assertNotIn('lies_deg', shots[2]['state']['actors'][0]['placement'])

    def test_the_block_says_which_way_the_body_points_and_who_is_at_which_hand(self):
        shot = self.shot(down(), at_hand('Brute', 'right'), at_hand('Beard', 'left'))
        line = lying_line(panel_blocking(shot, None, REFS.get))
        self.assertIn("Josh on the back, head end toward the background, feet toward the camera", line)
        self.assertIn("Brute is at Josh's own right hand", line)
        self.assertIn("Beard is at Josh's own left hand", line)
        self.assertIsNone(lying_line(panel_blocking(self.shot(actor('Josh', 'clearing')), None, REFS.get)))
