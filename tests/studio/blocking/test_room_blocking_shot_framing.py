"""Room blocking shot framing behavior."""
import math
import unittest
from lib.studio.geometry.blocking.blocking import project
from lib.studio.geometry.blocking.annotation import annotate
from lib.studio.geometry.blocking.camera_rig import panel_camera
from lib.studio.geometry.blocking.prompt_block import blocking_block
from lib.studio.geometry.blocking.room_blocking import panel_blocking
from lib.studio.geometry.blocking.place_lines import prop_lines
from lib.studio.geometry.positions.room_solids import solid_parts
from tests.support import ROOM_VIEWS, placement_actor as actor, placement_panel as panel


# The palazzo enfilade, cut down: the pair at the first hall's centre, the vault arch ahead of them.
SUITES = {'room_m': [6, 20], 'room_height_m': 4, 'objects': [
    {'id': 'vault-archway', 'label': 'Archway', 'x': 0.5, 'y': 1.0, 'width_x': 0.3, 'depth_y': 0.02, 'height_m': 3,
     'facing_degrees_y': 180}],
    'zones': [{'id': 'entrance-threshold', 'x': 0.5, 'y': 0.03}, {'id': 'hall-left', 'x': 0.45, 'y': 0.1},
              {'id': 'hall-right', 'x': 0.6, 'y': 0.1}, {'id': 'near-spot', 'x': 0.5, 'y': 0.1},
              {'id': 'far-spot', 'x': 0.5, 'y': 0.185}, {'id': 'doorstep', 'x': 0.62, 'y': 0.09},
              {'id': 'by-arch', 'x': 0.5, 'y': 0.97}, {'id': 'wine-row', 'x': 0.5, 'y': 0.9}]}


SUITES_REFS = {f'Suites-{v}': {'type': 'Room', **({'anchor_points': SUITES} if v == 'View-From-Entrance' else {})}
               for v in ROOM_VIEWS}


MONTRESOR = actor('Montresor', 'hall-left', gaze='[vault-archway]')


FORTUNATO = actor('Fortunato', 'hall-right', gaze='[vault-archway]')


def wide(camera_position, *actors):
    p = panel(*actors, ref='Suites-View-From-Entrance', scale='WS', camera_position=camera_position,
              drama_requirements={'shot_scale': 'WS', 'focus_priority': {'primary_target': 'Montresor'}})
    p['state']['must_show'] = [a['name'] for a in actors]
    return p


class PairFromBehindTests(unittest.TestCase):
    def test_a_pair_from_behind_is_no_point_of_view(self):
        """S2P1: 'Montresor and Fortunato from behind … toward vault-archway' put the lens 0.7 m behind Montresor's
        head; Fortunato beside him was out of frame."""
        b = panel_blocking(wide('at entrance-threshold, Montresor and Fortunato from behind facing toward '
                                'vault-archway', MONTRESOR, FORTUNATO), None, SUITES_REFS.get, '16:9')
        self.assertEqual(b.framed, {'Montresor', 'Fortunato'})
        self.assertEqual(b.pov, '')

    def test_one_person_from_behind_keeps_the_point_of_view(self):
        b = panel_blocking(wide('Montresor from behind toward vault-archway', MONTRESOR), None, SUITES_REFS.get, '16:9')
        self.assertIn('Montresor →', b.pov)

    def test_a_medium_look_past_one_at_another_is_no_two_shot(self):
        b = panel_blocking({**wide('Montresor from behind toward vault-archway', MONTRESOR,
                                   actor('Fortunato', 'vault-archway', gaze='Montresor')), 'scale': 'MS'},
                           None, SUITES_REFS.get, '16:9')
        self.assertEqual(b.framed, {'Montresor', 'Fortunato'})
        self.assertIn('Shot size: medium shot', blocking_block(b))


class NamedShoulderTests(unittest.TestCase):
    def test_over_a_shoulder_at_an_anchor_keeps_the_shoulder(self):
        """S1P9: 'at cobblestone-roadway, over Fortunato's shoulder onto Montresor' put the lens at the roadway;
        Fortunato was dropped from the shot."""
        p = panel(actor('Montresor', 'far-spot', gaze='Fortunato'), actor('Fortunato', 'near-spot', gaze='Montresor'),
                  ref='Suites-View-From-Entrance', scale='CU',
                  camera_position="at doorstep, over Fortunato's shoulder onto Montresor",
                  drama_requirements={'shot_scale': 'CU', 'composition_style': 'Over-the-shoulder', 'focus_priority': {
                      'primary_target': 'Montresor', 'secondary_target': 'Fortunato'}})
        p['state']['must_show'] = ['Fortunato']
        b = panel_blocking(p, None, SUITES_REFS.get, '16:9')
        self.assertEqual((b.ots, b.framed), ('Fortunato', {'Montresor', 'Fortunato'}))


def angled(scale, angle, camera_position=''):
    return panel(actor('Montresor', 'far-spot'), ref='Suites-View-From-Entrance', scale=scale,
                 camera_position=camera_position, drama_requirements={
                     'shot_scale': scale, 'camera_angle': angle, 'focus_priority': {'primary_target': 'Montresor'}})


class WideFromBehindTests(unittest.TestCase):
    def test_a_wide_shot_from_behind_holds_the_figure_an_over_the_shoulder_the_shoulder(self):
        def run(camera_position):
            b = panel_blocking(wide(camera_position, actor('Montresor', 'far-spot', gaze='[vault-archway]')), None,
                               SUITES_REFS.get, '16:9')
            self.assertIn('Montresor →', b.pov)
            return math.dist(b.camera.position[:2], b.poses['Montresor'].metres(b.room_m))
        self.assertGreater(run('Montresor from behind toward vault-archway'), 2.0)
        self.assertLess(run("over Montresor's shoulder toward vault-archway"), 1.0)


    def test_and_never_from_inside_a_rock(self):
        rock = {'id': 'rock', 'label': 'Rock', 'placement': 'floor', 'x': 0.5, 'y': 0.05, 'width_x': 0.3, 'depth_y': 0.05,
                'height_m': 2.0}
        refs = {**SUITES_REFS, 'Suites-View-From-Entrance': {
            'type': 'Room', 'anchor_points': {**SUITES, 'objects': [*SUITES['objects'], rock]}}}
        b = panel_blocking(wide('Montresor from behind toward vault-archway',
                                actor('Montresor', 'far-spot', gaze='[vault-archway]')), None, refs.get, '16:9')
        self.assertFalse([part for part, lo, hi in solid_parts(b.anchors, b.room_m)
                          if all(l <= c <= h for l, c, h in zip(lo, b.camera.position, hi))])
        pose = b.poses['Montresor']  # aside of the rock, not a step out of it at his back
        for z in (0.2, pose.head_z):
            u, v, _ = project(b.camera, (*pose.metres(b.room_m), z))
            self.assertTrue(0 < u < 1 and 0 < v < 1, (u, v))

    def test_a_medium_shot_from_behind_a_body_on_the_ground_stands_past_the_feet(self):
        for posture, pose in (('lying', 'lying prone on the floor'), ('crawling', 'on hands and knees')):
            with self.subTest(posture):
                low = actor('Montresor', 'by-arch', gaze='[vault-archway]', pose=pose)
                low['placement'] = {**low['placement'], 'posture': posture}
                p = {**wide('Montresor from behind toward vault-archway', low), 'scale': 'MS'}
                p['drama_requirements']['shot_scale'] = 'MS'
                b = panel_blocking(p, None, SUITES_REFS.get, '16:9')
                self.assertEqual(b.poses['Montresor'].posture, posture)
                self.assertGreater(math.dist(b.camera.position[:2], b.poses['Montresor'].metres(b.room_m)), 1.7)


class PushedNearTests(unittest.TestCase):
    LEDGE = {'id': 'ledge', 'label': 'Stone ledge', 'placement': 'floor', 'x': 0.5, 'y': 0.825, 'width_x': 0.9, 'depth_y': 0.08,
             'height_m': 1.5}

    def lens(self, angle, *ledge):
        """(metres under the face, metres from it) of the view's lens on a man at the ledge."""
        p = angled('MCU', angle)
        p['state']['actors'] = [actor('Montresor', 'wine-row', gaze='[entrance-threshold]')]
        b = panel_blocking(p, None, SUITES_REFS.get, '16:9')
        anchors = {**SUITES, 'objects': [*SUITES['objects'], *ledge]}
        cam = panel_camera(p, 'View-From-Entrance', b.poses, b.room_m, b.room_h, (16, 9), anchors)[0]
        return cam.target[2] - cam.position[2], math.dist(cam.position[:2], cam.target[:2])

    def test_a_low_lens_a_ledge_pushes_to_the_face_rises_to_the_eyes(self):
        low, run = self.lens('Low-angle')
        self.assertGreater(low, 0.3)
        self.assertGreater(run, 1.0)
        low, run = self.lens('Low-angle', self.LEDGE)
        self.assertLess(run, 0.6)
        self.assertAlmostEqual(low, 0.0)

    def test_a_lens_never_steps_through_the_man_out_of_a_ledge(self):
        for y in (0.825, 0.835):  # the second leaves no room between the ledge and the face
            p = angled('MCU', 'Low-angle')
            p['state']['actors'] = [actor('Montresor', 'wine-row', gaze='[entrance-threshold]')]
            b = panel_blocking(p, None, SUITES_REFS.get, '16:9')
            cam = panel_camera(p, 'View-From-Entrance', b.poses, b.room_m, b.room_h, (16, 9),
                               {**SUITES, 'objects': [*SUITES['objects'], {**self.LEDGE, 'y': y}]})[0]
            self.assertLess(cam.position[1], cam.target[1], y)


class CameraAngleTests(unittest.TestCase):
    def test_a_close_shot_takes_its_angle(self):
        """S1P7 High-angle CU, S1P11 Low-angle CU: camera_z == camera_look_z."""
        cams = {a: panel_blocking(angled('CU', a), None, SUITES_REFS.get, '16:9').camera
                for a in ('Low-angle', 'Eye-level', 'High-angle')}
        self.assertLess(cams['Low-angle'].position[2], cams['Low-angle'].target[2] - 0.3)
        self.assertAlmostEqual(cams['Eye-level'].position[2], cams['Eye-level'].target[2])
        self.assertGreater(cams['High-angle'].position[2], cams['High-angle'].target[2] + 0.3)

    def test_an_angled_face_still_shows_its_features(self):
        """Sevens.07 S2P6, S3P2: a high ECU showed the crown, a low one the chest over the chin."""
        for at in ('', 'at doorstep'):
            for angle in ('Low-angle', 'High-angle'):
                cam = panel_blocking(angled('ECU', angle, at), None, SUITES_REFS.get, '9:16').camera
                rise = abs(cam.position[2] - cam.target[2])
                self.assertGreater(rise, 0.1, (at, angle))
                self.assertLessEqual(math.degrees(math.atan2(rise, math.dist(cam.position[:2], cam.target[:2]))), 36, (at, angle))

    def test_a_named_camera_takes_its_angle(self):
        low = panel_blocking(angled('WS', 'Low-angle', 'at doorstep'), None, SUITES_REFS.get, '16:9').camera
        self.assertLess(low.position[2], 1.0)


class WallWideShotTests(unittest.TestCase):
    def test_a_wide_shot_named_at_a_wall_backs_off_behind_it(self):
        """S7P1: WS 'near far-masonry-wall' with Montresor 0.5 m ahead: the wall stopped the camera, the head was
        at the frame's top edge, the legs off it."""
        p = panel(actor('Montresor', 'by-arch'), ref='Suites-View-To-Entrance', scale='WS',
                  camera_position='near vault-archway, Montresor from the front',
                  drama_requirements={'shot_scale': 'WS', 'focus_priority': {'primary_target': 'Montresor'}})
        b = panel_blocking(p, None, SUITES_REFS.get, '16:9')
        pose = b.poses['Montresor']
        x, y = pose.metres(b.room_m)
        for z in (pose.head_z + 0.1, 0.5):  # head to knees: a wide shot aims at the chest
            self.assertTrue(0 <= project(b.camera, (x, y, z))[1] <= 1, z)
        self.assertGreater(b.cut_back, 0)


class DistantPropTests(unittest.TestCase):
    def shot(self, scale):
        p = angled(scale, 'Eye-level')
        p['state']['props'] = [{'name': 'Medoc-Bottle', 'position': 'resting upright on [wine-row]'}]
        p['references'] = ['Montresor', 'Medoc-Bottle']
        return p

    def test_a_close_shot_drops_a_prop_resting_far_off(self):
        """S4P7/P8: CU on Montresor 13–19 m past the bottles; the bottle ref went to the image model."""
        p = self.shot('CU')
        annotate([{'scene_id': 1, 'panels': [p]}], SUITES_REFS.get, '16:9')
        self.assertNotIn('Medoc-Bottle', p['references'])
        self.assertEqual(prop_lines(panel_blocking(p, None, SUITES_REFS.get, '16:9')), [])

    def test_a_wide_shot_keeps_it(self):
        p = self.shot('WS')
        annotate([{'scene_id': 1, 'panels': [p]}], SUITES_REFS.get, '16:9')
        self.assertIn('Medoc-Bottle', p['references'])
