"""Room blocking: single lines and screen direction."""
import math
import unittest
from lib.studio.geometry.blocking.blocking import project
from tests.support import CAFE_REFS as REFS, blocking_actor as actor, blocking_panel as panel
from lib.studio.geometry.blocking.camera_rig import _faces, _line_side, _off_side
from lib.studio.geometry.blocking.annotation import annotate
from lib.studio.geometry.blocking.room_blocking import panel_blocking
from lib.studio.geometry.positions.positions import Pose


class LineThroughTheEntranceTests(unittest.TestCase):
    def test_their_names_do_not_pick_the_side(self):
        # Unforgiven-v3 S1P7/P8: Ned, Munny and the Kid one behind the other on the entrance camera's axis
        near, far = Pose(0.5, 0.58, 180, 'standing', None, None), Pose(0.5, 0.68, 180, 'standing', None, None)
        for poses in ({'Ann': near, 'Max': far}, {'Ann': far, 'Max': near}):
            self.assertEqual(_line_side('Ann', 'Max', poses, (18, 8)), (1.0, 0.0))

    def test_a_line_beside_the_entrance_keeps_its_side(self):
        for x, side in ((0.3, 1.0), (0.7, -1.0)):
            poses = {n: Pose(x, y, 180, 'standing', None, None) for n, y in (('Ann', 0.58), ('Max', 0.68))}
            self.assertEqual(_line_side('Ann', 'Max', poses, (18, 8))[0], side)


class LineReachTests(unittest.TestCase):
    """Unforgiven-v3 S1P5: a man down and the cowboys 47 m off kept a two-shot's line, so a side wall was filmed."""

    def turned(self, far_y):
        field = {'room_m': [40, 100], 'objects': [], 'zones': [{'id': 'near', 'x': 0.557, 'y': 0.57},
                                                               {'id': 'far', 'x': 0.462, 'y': far_y}]}
        refs = {f'Field-{v}': {'type': 'Outdoor', **({'anchor_points': field} if v == 'View-Primary' else {})}
                for v in ('View-Primary', 'View-Opposite', 'View-Ortho-Primary', 'View-Ortho-Opposite',
                          'View-Primary-Ortho-Wide', 'View-Primary-Opposite-Ortho-Wide')}
        people = (actor(n, '', gaze_target=o, placement={'anchor': a, 'relation': 'at', 'posture': 'standing'})
                  for n, o, a in (('Davey', 'Slim', 'near'), ('Slim', 'Davey', 'far')))
        b = panel_blocking(panel(*people, ref='Field-View-Opposite', drama_requirements={'camera_angle': 'High-angle'}),
                           None, refs.get, '16:9')
        return b.suffix, b.turned

    def test_two_far_apart_keep_the_view_asked(self):
        self.assertEqual(self.turned(0.1), ('View-Opposite', None))

    def test_two_who_talk_keep_their_line(self):
        self.assertIn('crosses the line between Davey and Slim', self.turned(0.5)[1])


class SingleLineTests(unittest.TestCase):
    """Amontillado: shot/reverse singles of Montresor and Fortunato, the partner off-frame, crossed the 180° line."""
    VIEWS = ('View-From-Entrance', 'View-To-Entrance', 'View-From-Left-Wall', 'View-From-Right-Wall',
             'View-Center-To-Far', 'View-Center-To-Entrance', 'View-By-Far-Wall', 'View-By-Entrance')
    PAIR = ('Montresor', 'Fortunato')

    def single(self, who, view, spots, views=VIEWS):
        room = {'room_m': [8, 8], 'room_height_m': 3, 'objects': [], 'zones': [
            {'id': 'entrance-threshold', 'x': 0.5, 'y': 0.04},
            *({'id': f'{n.lower()}-spot', 'x': x, 'y': y} for n, (x, y) in zip(self.PAIR, spots))]}
        refs = {f'Den-{v}': {'type': 'Room', **({'anchor_points': room} if v == 'View-From-Entrance' else {})}
                for v in views}
        other = ({*self.PAIR} - {who}).pop()
        p = panel(*(actor(n, '', in_frame=n == who, gaze_target=o, placement={
            'anchor': f'{n.lower()}-spot', 'relation': 'at', 'posture': 'standing'}) for n, o in zip(self.PAIR, self.PAIR[::-1])),
                  ref=f'Den-{view}', scale='CU', drama_requirements={'shot_scale': 'CU', 'focus_priority': {'primary_target': who}})
        b = panel_blocking(p, None, refs.get, '9:16')
        return b, _off_side(b.camera, who, other, b.poses, b.room_m)

    def looks_right(self, b, who):
        """The subject's eyeline points to frame-right."""
        x, y = b.poses[who].metres(b.room_m)
        rad = math.radians(b.poses[who].facing_deg)
        return project(b.camera, (x + math.sin(rad), y - math.cos(rad), 1.6))[0] > project(b.camera, (x, y, 1.6))[0]

    def test_a_single_from_across_the_line_turns_to_the_master_side(self):
        b, off = self.single('Montresor', 'View-To-Entrance', ((0.35, 0.6), (0.6, 0.4)))
        self.assertFalse(off)
        self.assertEqual(b.suffix, 'View-Center-To-Far')  # the depth station nearest the camera, 4 m in
        self.assertIn('crosses the line between Montresor and Fortunato', b.turned)
        self.assertTrue(_faces(b.camera, b.poses, ['Montresor'], b.room_m))

    def test_shot_and_reverse_singles_look_to_opposite_frame_sides(self):
        shots = [self.single(who, 'View-To-Entrance', ((0.35, 0.6), (0.6, 0.4))) for who in self.PAIR]
        self.assertEqual([off for _, off in shots], [False, False])
        self.assertNotEqual(*(self.looks_right(b, who) for (b, _), who in zip(shots, self.PAIR)))

    def test_the_face_wins_over_the_line(self):
        """Only the far-wall camera sees Montresor's face, across the line: the single keeps it."""
        for view in ('View-From-Entrance', 'View-To-Entrance'):
            b, off = self.single('Montresor', view, ((0.3, 0.3), (0.7, 0.7)), ('View-From-Entrance', 'View-To-Entrance'))
            self.assertEqual((b.suffix, off), ('View-To-Entrance', True), view)
            self.assertTrue(_faces(b.camera, b.poses, ['Montresor'], b.room_m))


class ScreenDirectionTests(unittest.TestCase):
    """Entries, exits and off-frame looks in screen terms, from the actor's spot in the next panel."""

    def scene(self, scale='CU'):
        first = panel(actor('Max', 'standing at the [long-sofa]', gaze_target='Ann'),
                      actor('Ann', 'standing at the [window-zone]', in_frame=False), scale=scale)
        second = panel(actor('Max', 'standing at the [window-zone]'), actor('Ann', 'standing at the [long-sofa]'))
        scene = {'scene_id': 1, 'panels': [{**first, 'panel_index': 1}, {**second, 'panel_index': 2}]}
        annotate([scene], REFS.get)
        return scene['panels']

    def test_a_time_cut_ahead_makes_no_exit(self):
        scene = {'scene_id': 1, 'panels': [{**p, 'panel_index': i} for i, p in enumerate(self.scene(), 1)]}
        scene['panels'][1]['state']['time_cut'] = True
        annotate([scene], REFS.get)
        self.assertEqual(scene['panels'][0]['screen_directions'], ['Max looks off-screen to the right.'])

    def test_a_next_panel_in_another_place_makes_no_exit(self):
        scene = {'scene_id': 1, 'panels': self.scene()}
        elsewhere = {**REFS, **{name.replace('Cafe', 'Bar'): info for name, info in REFS.items()}}
        scene['panels'][1]['location_references'] = ['Bar-View-From-Entrance']
        annotate([scene], elsewhere.get)
        self.assertTrue(scene['panels'][1]['location_references'][0].startswith('Bar-'))
        self.assertEqual(scene['panels'][0]['screen_directions'], ['Max looks off-screen to the right.'])

    def test_half_out_of_frame_is_no_exit(self):
        """Dopusk S2P3: he steps up to the fallen man and speaks, a shoulder still in frame."""
        from lib.studio.geometry.blocking.blocking import Camera
        from lib.studio.geometry.blocking.screen_moves import _half_in
        camera = Camera((0.0, 0.0, 1.5), (0.0, 5.0, 1.5), 60.0, 36.0)  # the edge is 1.15 m aside at 2 m
        self.assertEqual([_half_in(camera, (x, 2.0, 1.6)) for x in (-1.3, 1.3, -1.6, 1.6)], [True, True, False, False])

    def test_exit_entry_and_off_frame_look(self):
        from lib.animation.prompt_builder import _location_map
        first, second = self.scene()
        self.assertEqual(first['screen_directions'], [
            'Max walks out of frame off-screen right; the camera holds and does not follow.',
            'Max looks off-screen to the right.',
            'Ann enters from off-screen right and moves toward the center of the frame.'])
        self.assertNotIn('screen_directions', second)  # the last panel has no next spot
        self.assertIn('On screen: Max walks out of frame', _location_map(first))
