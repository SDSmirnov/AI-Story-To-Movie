"""The background of an outdoor shot is the view its lens looks along, not the one whose station it stands at."""
import unittest

from lib.studio.geometry.blocking.annotation import annotate
from lib.studio.geometry.blocking.blocking import Camera
from lib.studio.geometry.blocking.room_blocking import panel_blocking
from lib.studio.geometry.blocking.view_choice import panned_view
from tests.support import blocking_actor as actor, blocking_panel as panel

CANYON = {'room_m': [40, 100], 'room_height_m': 25, 'station': [0.5, 0.25], 'objects': [], 'zones': [
    {'id': 'fire', 'x': 0.53, 'y': 0.09}, {'id': 'rocks', 'x': 0.476, 'y': 0.1},
    {'id': 'floor-center', 'x': 0.55, 'y': 0.57}, {'id': 'boulders', 'x': 0.55, 'y': 0.72}],
    'custom_stations': {'View-Opposite': [0.436, 0.75, 0.0, -1.0]}}
VIEWS = ('View-Primary', 'View-Opposite', 'View-Ortho-Primary', 'View-Ortho-Opposite', 'View-Primary-Ortho-Wide',
         'View-Primary-Opposite-Ortho-Wide')
WIDE = 'View-Primary-Opposite-Ortho-Wide'
REFS = {f'Canyon-{v}': {'type': 'Outdoor', **({'anchor_points': CANYON} if v == 'View-Primary' else {})} for v in VIEWS}


def picked(target, people=((22, 57), (21, 9)), suffix=WIDE, base='Canyon'):
    return panned_view(base, suffix, Camera((35.5, 82.7, 12.0), target, 29.0, 16.6), CANYON, REFS.get, list(people))


def wide_shot(stored, camera_position):
    people = [actor(n, '', gaze_target=g, placement={'anchor': a, 'relation': 'at', 'posture': 'standing'})
              for n, g, a in (('Davey', 'Pony', 'fire'), ('Slim', 'Davey', 'rocks'), ('Pony', '[fire]', 'floor-center'))]
    shot = panel(*people, ref=f'Canyon-{stored}', scale='WS', camera_position=camera_position, camera_anchor='boulders',
                 drama_requirements={'shot_scale': 'WS', 'camera_angle': 'High-angle',
                                     'focus_priority': {'primary_target': 'Davey', 'secondary_target': 'Pony'}})
    shot['state']['must_show'] = ['Pony', 'Davey', 'Slim']
    return shot


class PannedViewTests(unittest.TestCase):
    def test_a_lens_panned_off_its_view_films_the_nearer_heading(self):
        self.assertEqual(picked((16.2, 27.0, 0.0)), 'View-Opposite')

    def test_a_lens_along_its_view_keeps_it(self):
        self.assertEqual(picked((2.7, 59.7, 0.0)), WIDE)

    def test_a_view_with_the_people_behind_its_station_is_no_background(self):
        self.assertEqual(picked((16.2, 27.0, 0.0), people=((20, 80),)), WIDE)

    def test_a_view_the_camera_position_names_stays(self):
        shot = wide_shot('View-Opposite', f'from Canyon-{WIDE}, Davey from the front')
        b = panel_blocking(shot, None, REFS.get, '16:9')
        self.assertEqual(b.suffix, WIDE)
        self.assertEqual(panned_view(b.location, WIDE, b.camera, b.anchors, REFS.get, [b.poses[n].metres(b.room_m) for n in b.framed]),
                         'View-Opposite')  # what the guard holds off

    def test_straight_down_has_no_heading(self):
        self.assertEqual(picked((35.5, 82.7, 0.0)), WIDE)

    def test_the_wide_shot_of_a_fire_and_a_far_pony_stays_put_when_run_again(self):
        """Unforgiven-v3 S1P3: from the wide view's station toward the fire, on the picture of the side wall."""
        for stored in ('View-Opposite', WIDE):
            shot = wide_shot(stored, 'at the canyon floor, Davey from the front')
            annotate([{'scene_id': 1, 'panels': [shot]}], REFS.get, '16:9')
            self.assertEqual(shot['location_references'], ['Canyon-View-Opposite'], stored)
            b = panel_blocking(shot, None, REFS.get, '16:9')
            self.assertEqual((b.suffix, b.framed), ('View-Opposite', {'Davey', 'Slim', 'Pony'}))
