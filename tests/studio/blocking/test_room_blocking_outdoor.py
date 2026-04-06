"""Room blocking outdoor behavior."""
import math
import dataclasses
import unittest
from lib.studio.geometry.positions.positions import resolve
from lib.studio.geometry.blocking.annotation import annotate
from lib.studio.geometry.blocking.people_lines import _hand_side, actor_lines
from lib.studio.geometry.blocking.prompt_block import blocking_block
from lib.studio.geometry.blocking.room_blocking import outsized, panel_blocking
from lib.studio.geometry.blocking.sketch_specs import sketch_spec
from lib.studio.geometry.render3d.held import Held


PLACE = 'Slope'


ANCHORS = {'room_m': [60, 60], 'station': [0.5, 0.2], 'objects': [], 'zones': [
    {'id': 'station-zone', 'label': 'Station', 'x': 0.5, 'y': 0.2},
    {'id': 'mid-slope-zone', 'label': 'Mid slope', 'x': 0.5, 'y': 0.5},
    {'id': 'east-slope-zone', 'label': 'East slope', 'x': 0.6, 'y': 0.5},
    {'id': 'ridge-crest-zone', 'label': 'Ridge crest', 'x': 0.5, 'y': 0.8}]}


VIEWS = ('View-Primary', 'View-Opposite', 'View-Ortho-Primary', 'View-Ortho-Opposite')


REFS = {f'{PLACE}-{v}': {'type': 'Outdoor', **({'anchor_points': ANCHORS} if v == 'View-Primary' else {})}
        for v in VIEWS}


REFS |= {
    'Kenne': {'visual_desc': 'A monk, 39, lean. A bowl of elixir hovers above the folded palms of the giant figure.'},
    'Amida': {'visual_desc': 'Photorealistic depiction of a colossal supernatural Buddha figure on a lotus.'},
    'Guard': {'visual_desc': 'A warrior-monk.'},
}


def actor(name, at, in_frame=True, gaze=''):
    return {'name': name, 'visual_ref': name, 'in_frame': in_frame, 'gaze_target': gaze, 'vehicle_position': 'none',
            'placement': {'anchor': at, 'relation': 'at', 'posture': 'standing'}}


def panel(*actors, view='View-Primary', scale='WS', **extra):
    return {'panel_index': 1, 'scale': scale, 'location_references': [f'{PLACE}-{view}'],
            'state': {'actors': list(actors)}, **extra}


KENNE = actor('Kenne', 'station-zone', gaze='[ridge-crest-zone]')


class GazeTests(unittest.TestCase):
    def test_a_landmark_in_the_gaze_turns_the_body(self):
        pose = resolve(panel(KENNE), ANCHORS)['Kenne']
        self.assertAlmostEqual(pose.facing_deg, 180, delta=1)  # toward +y: the crest


class StandOffTests(unittest.TestCase):
    def test_a_wide_shot_does_not_start_at_the_shoulder_of_someone_at_its_spot(self):
        b = panel_blocking(panel(KENNE, actor('Guard', 'mid-slope-zone')), None, REFS.get, '16:9')
        # whole body in a ~40° frame height (the view may turn to show the Guard beside Kenne, not behind him)
        self.assertGreater(math.dist(b.poses['Kenne'].metres(b.room_m), b.camera.position[:2]), 2.5)

    def test_a_camera_named_at_their_spot_backs_off_too(self):
        b = panel_blocking(panel(KENNE, actor('Guard', 'mid-slope-zone'), camera_position='near station-zone'),
                           None, REFS.get, '16:9')
        self.assertGreater(math.dist(b.poses['Kenne'].metres(b.room_m), b.camera.position[:2]), 2.5)


class FacingViewTests(unittest.TestCase):
    def test_a_close_shot_turns_to_the_view_that_sees_the_face(self):
        p = panel(KENNE, scale='CU')
        self.assertEqual(panel_blocking(p, None, REFS.get, '16:9').suffix, 'View-Opposite')
        stats = annotate([{'scene_id': 1, 'panels': [p]}], REFS.get, '16:9')
        self.assertEqual(p['location_references'], [f'{PLACE}-View-Opposite'])
        self.assertIn('→ View-Opposite', stats['camera_fixed'][0][2])

    def test_a_close_shot_on_a_face_keeps_its_view(self):
        toward_lens = panel(actor('Guard', 'mid-slope-zone', gaze='[station-zone]'), scale='CU')
        self.assertEqual(panel_blocking(toward_lens, None, REFS.get, '16:9').suffix, 'View-Primary')

    def test_a_wide_shot_keeps_its_view(self):
        self.assertEqual(panel_blocking(panel(KENNE), None, REFS.get, '16:9').suffix, 'View-Primary')


class OutsizedTests(unittest.TestCase):
    def test_a_colossal_being_is_left_to_the_text(self):
        self.assertTrue(outsized(REFS['Amida']))
        self.assertFalse(outsized(REFS['Kenne']))  # the hovering bowl is not what he is
        self.assertFalse(outsized({**REFS['Amida'], 'human_scale': True}))
        b = panel_blocking(panel(KENNE, actor('Amida', 'ridge-crest-zone')), None, REFS.get, '16:9')
        self.assertNotIn('Amida', b.poses)
        self.assertIn('Amida: not one human figure', blocking_block(b))
        self.assertIsNone(panel_blocking(panel(actor('Amida', 'ridge-crest-zone')), None, REFS.get, '16:9'))

    def test_a_crowd_is_left_to_the_text(self):
        self.assertTrue(outsized({'name': 'Crowd', 'visual_desc': 'Guests and press photographers'}))
        self.assertTrue(outsized({'name': 'Press', 'visual_desc': 'A densely packed crowd of roughly thirty adults'}))
        self.assertFalse(outsized({'name': 'Bride', 'visual_desc': 'A young woman standing in a crowd of guests'}))


class OutOfFrameTests(unittest.TestCase):
    def test_someone_the_story_keeps_unseen_is_never_drawn(self):
        hidden = panel(KENNE, actor('Guard', 'mid-slope-zone', in_frame=False))
        self.assertNotIn('Guard', panel_blocking(hidden, None, REFS.get, '16:9').framed)  # behind Kenne's head (S5P2)
        p = panel(KENNE, actor('Guard', 'east-slope-zone', in_frame=False))
        self.assertIn('Guard', panel_blocking(p, None, REFS.get, '16:9').framed)  # the camera shows him: drawn
        p['state']['must_hide'] = ['Guard']
        b = panel_blocking(p, None, REFS.get, '16:9')
        self.assertIn('Guard (standing, at [east-slope-zone]): out of frame in this shot — do not draw', blocking_block(b))
        self.assertNotIn('behind the camera', blocking_block(b))

    def test_someone_behind_the_camera_is_not_told_to_reach_in(self):
        b = panel_blocking(panel(KENNE, actor('Guard', 'east-slope-zone', in_frame=False)), None, REFS.get, '16:9')
        (x, y, _), (tx, ty, _) = b.camera.position, b.camera.target
        pose = dataclasses.replace(b.poses['Guard'], x=(2 * x - tx) / b.room_m[0], y=(2 * y - ty) / b.room_m[1])
        away = dataclasses.replace(b, poses={**b.poses, 'Guard': pose}, hidden=frozenset({'Guard'}), framed=b.framed - {'Guard'})
        [line] = [l for l in actor_lines(away) if l.startswith('- Guard')]
        self.assertTrue(line.endswith('do not draw this person.'))

    def test_someone_at_a_cave_mouth_is_measured_by_it(self):
        b = panel_blocking(panel(KENNE), None, REFS.get, '16:9')
        pose = b.poses['Kenne']
        for high, leaf, told in ((2.8, 'open', True), (1.9, 'open', False), (2.8, '', False)):
            arch = {'id': 'cave-mouth', 'x': pose.x, 'y': pose.y, 'z': (pose.floor_m + high / 2) / b.room_h, 'width_x': 0.02, 'depth_y': 0.02,
                    'height_m': high, 'category': 'generic', 'placement': 'wall', 'leaf_state': leaf}
            at = dataclasses.replace(b, anchors={**b.anchors, 'objects': [*b.anchors['objects'], arch]})
            self.assertEqual('size against [cave-mouth]: it is 2.8 m high' in '\n'.join(actor_lines(at)), told, (high, leaf))

    def test_the_hand_that_holds_is_told_by_its_side_of_the_frame(self):
        b = panel_blocking(panel(KENNE), None, REFS.get, '16:9')
        (x, y, _), (tx, ty, _) = b.camera.position, b.camera.target
        away = math.degrees(math.atan2(tx - x, -(ty - y)))
        name = next(iter(b.poses))
        for turn, how, said in ((0, 'in the right hand', 'right hand is on the frame-right side'), (0, 'in the left hand', 'left hand is on the frame-left side'),
                                (180, 'in the right hand', 'right hand is on the frame-left side'), (90, 'in the right hand', 'right hand is the far one'),
                                (-90, 'in the right hand', 'right hand is the near one')):
            turned = dataclasses.replace(b, poses={name: dataclasses.replace(b.poses[name], facing_deg=(away + turn) % 360, body_deg=None)})
            self.assertIn(said, _hand_side(turned, name, how), (turn, how))
        self.assertEqual(_hand_side(b, name, 'in both hands'), '')

    def test_a_hand_off_the_frame_is_told_so_and_the_other_arm_named(self):
        b = panel_blocking(panel(KENNE), None, REFS.get, '16:9')
        name = next(iter(b.poses))
        held = dataclasses.replace(b, grips=((name, Held('pole', 0.9, 'low')),))
        head = b.poses[name].metres(b.room_m)
        close = dataclasses.replace(held, camera=dataclasses.replace(b.camera, position=(head[0], head[1] - 0.8, 1.7), target=(head[0], head[1] + 5, 1.7)))
        self.assertNotIn('past the edge', _hand_side(held, name, 'in the right hand'))
        self.assertIn('past the edge of this frame', _hand_side(close, name, 'in the right hand'))
        self.assertRegex(_hand_side(close, name, 'in the right hand'), 'their left hand, on their frame-(left|right) side, does not hold it')

    def test_nobody_hidden_is_drawn(self):
        p = panel(KENNE, actor('Guard', 'east-slope-zone', in_frame=False))
        p['state']['must_hide'] = ['Guard']
        b = panel_blocking(p, None, REFS.get, '16:9')
        self.assertEqual([m['id'] for m in sketch_spec(b)['views'][0]['mannequins']], ['kenne'])
