"""A cut to someone still going the same way keeps the side of the frame they go to."""
import unittest

from lib.studio.geometry.blocking.annotation import annotate
from lib.studio.geometry.blocking.blocking import Camera
from lib.studio.geometry.blocking.travel import across
from tests.support import placement_actor as actor, placement_panel as panel

ROAD = {'room_m': [40, 60], 'room_height_m': 12, 'station': [0.5, 0.1], 'objects': [
    {'id': 'dirt-road', 'x': 0.5, 'y': 0.5, 'width_x': 0.3, 'depth_y': 0.9, 'height_m': 0.05}],
    'zones': [{'id': f'spot-{i}', 'x': 0.5, 'y': y} for i, y in enumerate((0.3, 0.5, 0.7, 0.9))] + [{'id': 'kerb', 'x': 0.03, 'y': 0.4}]}
REFS = {f'Road-{v}': {'type': 'Outdoor', **({'anchor_points': ROAD} if v == 'View-Primary' else {})}
        for v in ('View-Primary', 'View-Opposite', 'View-Ortho-Primary', 'View-Ortho-Opposite')}


def walk(index, view, start, toward, motion='walks on', scale='WS', **extra):
    ann = actor('Ann', f'spot-{start}', gaze=f'spot-{toward}') | {
        'motion_action': f'{motion} [spot-{toward}]', 'chest_direction': f'toward spot-{toward}'}
    return {**panel(ann, ref=f'Road-{view}', scale=scale), 'panel_index': index, **extra}


def cut(second):
    """(the way Ann faces in each of the two panels, the notes on a turned way)."""
    scene = {'scene_id': 1, 'location': 'Road-View-Primary', 'panels': [walk(1, 'View-Ortho-Primary', 0, 1), second]}
    stats = annotate([scene], REFS.get, '16:9')
    return [p['state']['actors'][0]['frame_facing'] for p in scene['panels']], [n for *_, n in stats['notes'] if 'the other way' in n]


class TravelTests(unittest.TestCase):
    def test_a_walk_goes_on_to_the_same_side_of_the_frame(self):
        """Dopusk S4P2: the rider went frame-left, then frame-right along the same road."""
        (first, second), notes = cut(walk(2, 'View-Ortho-Opposite', 1, 2))
        self.assertIn('frame-left', first)
        self.assertIn('frame-left', second)
        self.assertEqual(notes, [])

    def test_a_station_she_has_passed_gives_way(self):
        """Dopusk S4P2: a profile from the pole behind him saw his back; the one left was from across the road."""
        for extra in ({'camera_side': 'profile'}, {'camera_position': 'at spot-0, Ann in profile'}):
            with self.subTest(extra):
                (_, facing), _ = cut(walk(2, 'View-Primary', 1, 2, scale='MS', camera_anchor='spot-0', **extra))
                self.assertEqual(facing, 'in profile, facing frame-left')

    def test_a_panel_with_no_view_yet_is_blocked_too(self):
        del (second := walk(2, 'View-Primary', 1, 2, scale='MS', camera_anchor='spot-0', camera_side='profile'))['location_references']
        self.assertEqual(cut(second)[0][1], 'in profile, facing frame-left')

    def test_nobody_in_frame_is_lost_to_the_turn(self):
        second = walk(2, 'View-Ortho-Opposite', 1, 2, scale='MCU')
        second['state']['actors'].append(actor('Bob', 'kerb', gaze='spot-1'))  # beside the camera on her other side
        cut(second)
        self.assertEqual([a['in_frame'] for a in second['state']['actors']], [True, True])

    def test_a_flip_no_view_mends_is_a_note(self):
        (first, second), notes = cut(walk(2, 'View-Ortho-Opposite', 1, 2, camera_position='from Road-View-Ortho-Opposite'))
        self.assertNotEqual('frame-left' in first, 'frame-left' in second)
        self.assertEqual(len(notes), 1)

    def test_turning_back_arriving_or_a_time_cut_frees_the_camera(self):
        later = walk(2, 'View-Ortho-Opposite', 1, 2)
        later['state']['time_cut'] = True
        for name, second in (('back', walk(2, 'View-Ortho-Opposite', 1, 0)), ('time cut', later),
                             ('arrived', walk(2, 'View-Ortho-Opposite', 1, 2, motion='shifts his weight, looking at'))):
            with self.subTest(name):
                (_, facing), notes = cut(second)
                self.assertIn('frame-left' if name == 'back' else 'frame-right', facing)
                self.assertEqual(notes, [])

    def test_a_way_along_the_lens_has_no_side(self):
        camera = Camera((0, 0, 1.6), (0, 10, 1.6), 60, 40)
        self.assertEqual([across(camera, w) for w in ((1, 0), (-1, 0), (0, 1), (0.1, -0.995))], [1, -1, 0, 0])
