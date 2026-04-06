"""A crouching shooter rises until their eyes clear the low cover before them."""
import unittest

from lib.studio.geometry.blocking.prompt_block import blocking_block
from lib.studio.geometry.blocking.room_blocking import panel_blocking
from lib.studio.geometry.positions.positions import HEAD_Z, resolve
from lib.studio.geometry.rooms.room_geometry import rebased

VIEWS = ('View-Primary', 'View-Opposite', 'View-Ortho-Primary', 'View-Ortho-Opposite')


def ledge(*rocks):
    """Rocks as (id, x, y, height) on a 20 x 20 m place, 2 m wide and 1 m deep, y growing away from the entrance."""
    return rebased({'room_m': [20, 20], 'room_height_m': 12, 'objects': [
        {'id': i, 'label': 'rock', 'x': x, 'y': y, 'z': 0, 'width_x': 0.1, 'depth_y': 0.05, 'height_m': h, 'placement': 'floor'}
        for i, x, y, h in rocks], 'zones': [{'id': 'center-zone', 'x': 0.5, 'y': 0.5}]})


def panel(pose, motion='', gaze='[center-zone]', relation='behind', posture='crouching'):
    return {'panel_index': 1, 'location_references': ['Ledge-View-Primary'], 'scale': 'CU', 'camera_side': 'profile',
            'camera_position': 'Ned in profile', 'drama_requirements': {'shot_scale': 'CU', 'focus_priority': {'primary_target': 'Ned'}},
            'state': {'actors': [{'name': 'Ned', 'visual_ref': 'Ned', 'in_frame': True, 'pose': pose, 'motion_action': motion,
                                  'position': f'{relation} [rock]', 'gaze_target': gaze, 'chest_direction': 'toward [rock]',
                                  'placement': {'anchor': 'rock', 'relation': relation, 'posture': posture, 'distance_m': 0.3}}]}}


AIMING = 'crouching, the rifle against his cheek'
ROCK = ('rock', 0.5, 0.6, 1.2)


class RiseOverCoverTests(unittest.TestCase):
    def head(self, *rocks, **said):
        return resolve(panel(said.pop('pose', AIMING), gaze='[rock]', **said), ledge(*rocks))['Ned'].head_z

    def test_who_aims_over_cover_has_their_eyes_above_it(self):
        self.assertAlmostEqual(self.head(ROCK), 1.35)
        self.assertAlmostEqual(self.head(ROCK, pose='crouching', motion='aims the rifle down the drop'), 1.35)

    def test_who_hides_or_holds_the_gun_lowered_stays_low(self):
        for pose, motion in (('crouching behind the rock', 'turns his head'), ('crouching, the rifle lowered', 'aims again'),
                             ('crouching', 'demands why Max does not shoot'), ('crouching at the branding fire', ''), ('crouching at firing-gap-shoulder', '')):
            self.assertEqual(self.head(ROCK, pose=pose, motion=motion), HEAD_Z['crouching'], pose)

    def test_cover_too_high_or_below_the_eyes_raises_nobody(self):
        self.assertEqual(self.head(('rock', 0.5, 0.6, 2.2)), HEAD_Z['crouching'])
        self.assertEqual(self.head(('rock', 0.5, 0.6, 0.5)), HEAD_Z['crouching'])

    def test_on_a_platform_cover_is_measured_from_its_floor(self):
        deck = {'id': 'deck', 'label': 'deck', 'category': 'platform', 'x': 0.5, 'y': 0.5, 'z': 0, 'width_x': 0.3, 'depth_y': 0.1,
                'height_m': 1.2, 'placement': 'floor'}
        for top, rise in ((1.2, 0.0), (2.4, 0.45)):  # a rock on the ground level with the deck, one 1.2 m over it
            place = ledge(('rock', 0.5, 0.57, top))
            place['objects'].append(deck)
            shot = panel(AIMING, gaze='[rock]', relation='on')
            shot['state']['actors'][0] |= {'position': 'on [deck]', 'placement': {
                'anchor': 'deck', 'relation': 'on', 'posture': 'crouching', 'distance_m': 0}}
            ned = resolve(shot, place)['Ned']
            self.assertEqual((ned.floor_m, round(ned.rise_m, 2)), (1.2, rise), top)

    def test_only_cover_right_before_them_counts(self):
        far = self.head(('rock', 0.5, 0.6, 0.5), ('far-rock', 0.5, 0.9, 1.2))
        self.assertEqual(far, HEAD_Z['crouching'])
        self.assertAlmostEqual(self.head(('rock', 0.5, 0.6, 0.5), ('flank-rock', 0.58, 0.6, 1.2)), 1.35)  # a gap's side

    def test_a_standing_shooter_is_left_as_he_stands(self):
        self.assertEqual(self.head(ROCK, posture='standing', pose='standing, the rifle against his cheek'), HEAD_Z['standing'])

    def test_the_close_shot_and_its_text_follow_the_raised_eyes(self):
        refs = {f'Ledge-{v}': {'type': 'Outdoor', **({'anchor_points': ledge(ROCK)} if v == 'View-Primary' else {})} for v in VIEWS}
        b = panel_blocking(panel(AIMING, gaze='[rock]'), None, refs.get, '16:9')
        self.assertGreater(b.camera.position[2], 1.2)
        self.assertIn('crouching, risen until their eyes clear the top of the cover before them', blocking_block(b))


class RiseTogetherTests(unittest.TestCase):
    """Unforgiven-v3 S1P12, S2P9: Munny low at the shoulder of a risen Ned, whose head the frame cut."""
    def men(self, munny, kid='crouching', ned=AIMING, gap=0.5, posture='crouching'):
        shot = panel(ned, gaze='[rock]')
        for name, pose, target, m in (('Munny', munny, 'Ned', gap), ('Kid', kid, 'Munny', 0.5)):
            shot['state']['actors'].append({'name': name, 'visual_ref': name, 'in_frame': True, 'pose': pose, 'position': f'behind {target}',
                                            'gaze_target': '[rock]', 'placement': {'anchor': '', 'relation': 'behind', 'target': target,
                                                                                   'posture': posture, 'distance_m': m}})
        return resolve(shot, ledge(ROCK))

    def test_who_leans_over_a_risen_shoulder_rises_with_it(self):
        for pose in ('crouching, leaned in over Ned shoulder', "crouching at Ned's left shoulder", 'crouching, leaning in over his shoulder'):
            men = self.men(pose)
            self.assertAlmostEqual(men['Munny'].rise_m, men['Ned'].rise_m, msg=pose)
            self.assertEqual((men['Munny'].risen_with, men['Kid'].rise_m), ('Ned', 0.0), pose)

    def test_so_does_who_leans_over_theirs(self):
        men = self.men('crouching over Ned shoulder', "crouching, leaning over Munny's shoulder")
        self.assertAlmostEqual(men['Kid'].rise_m, men['Ned'].rise_m)

    def test_others_stay_low(self):
        for pose, said in (('crouching', {}), ('crouching, looks back over his shoulder', {}), ('crouching at firing-gap-shoulder', {}),
                           ('cowering at Ned shoulder', {}), ('crouching over Ned shoulder', {'gap': 4.0}),
                           ('crouching over Ned shoulder', {'ned': 'crouching'}), ('standing over Ned shoulder', {'posture': 'standing'})):
            self.assertEqual(self.men(pose, **said)['Munny'].rise_m, 0.0, (pose, said))
