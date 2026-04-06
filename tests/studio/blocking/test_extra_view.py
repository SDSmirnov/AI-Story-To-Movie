"""A second picture of the place for what fills the frame and the view's own picture, shot from its station, lacks."""
import unittest
from dataclasses import replace

from lib.studio.geometry.blocking.annotation import annotate
from lib.studio.geometry.blocking.extra_view import extra_view
from lib.studio.geometry.blocking.room_blocking import panel_blocking
from tests.support import blocking_actor as actor, blocking_panel as panel

VIEWS = ('View-Primary', 'View-Opposite', 'View-Ortho-Primary', 'View-Ortho-Opposite', 'View-Primary-Ortho-Wide',
         'View-Primary-Opposite-Ortho-Wide')
WIDE = 'Canyon-View-Primary-Opposite-Ortho-Wide'


def refs(station_y, views=VIEWS, station_x=0.436):
    canyon = {'room_m': [40, 100], 'room_height_m': 25, 'station': [0.5, 0.25],
              'objects': [{'id': 'boulders', 'label': 'two boulders', 'category': 'generic', 'x': 0.55, 'y': 0.72,
                           'width_x': 0.15, 'depth_y': 0.03, 'height_m': 2.2, 'placement': 'floor'}],
              'zones': [{'id': 'behind-boulders', 'x': 0.55, 'y': 0.76}, {'id': 'far-wall', 'x': 0.5, 'y': 0.95}],
              'custom_stations': {'View-Opposite': [station_x, station_y, 0.0, -1.0],
                                  'View-Primary-Opposite-Ortho-Wide': [0.8875, 0.827, -0.819, -0.574]}}
    return {f'Canyon-{v}': {'type': 'Outdoor', **({'anchor_points': canyon} if v == 'View-Primary' else {})} for v in views}


def shot():
    davey = actor('Davey', '', gaze_target='[boulders]',
                  placement={'anchor': 'behind-boulders', 'relation': 'at', 'posture': 'crouching'})
    return panel(davey, ref='Canyon-View-Opposite', scale='WS', camera_position='from the far wall, behind Davey',
                 camera_anchor='far-wall', drama_requirements={'shot_scale': 'WS', 'camera_angle': 'High-angle',
                                                               'focus_priority': {'primary_target': 'Davey'}})


def annotated(lookup):
    p = shot()
    annotate([{'scene_id': 1, 'panels': [p]}], lookup.get, '16:9')
    return p


class ExtraViewTests(unittest.TestCase):
    def test_boulders_beside_the_views_station_come_from_the_view_that_has_them_whole(self):
        """Unforgiven-v3 S6P5: the lens 20 m behind the station, the cover its man lies behind not in the picture."""
        p = annotated(refs(0.75))
        self.assertEqual(p['location_references'], ['Canyon-View-Opposite'])
        self.assertEqual(p['extra_location'], {'ref': WIDE, 'shows': ['boulders']})
        annotate([{'scene_id': 1, 'panels': [p]}], refs(0.75).get, '16:9')
        self.assertEqual(p['extra_location'], {'ref': WIDE, 'shows': ['boulders']})

    def test_a_picture_with_them_ahead_of_its_station_is_enough(self):
        self.assertNotIn('extra_location', annotated(refs(0.95)))

    def test_a_stale_extra_view_is_dropped(self):
        p = shot() | {'extra_location': {'ref': WIDE, 'shows': ['boulders']}}
        annotate([{'scene_id': 1, 'panels': [p]}], refs(0.95).get, '16:9')
        self.assertNotIn('extra_location', p)

    def test_a_view_from_the_other_side_does_not_do(self):
        lookup = refs(0.75, ('View-Primary', 'View-Opposite'))
        lookup['Canyon-View-Primary']['anchor_points']['station'] = [0.5, 0.5]  # near enough to show them large, from the front
        self.assertNotIn('extra_location', annotated(lookup))

    def test_a_close_shot_needs_none(self):
        lookup = refs(0.75).get
        p = annotated(refs(0.75))
        b = panel_blocking(p, None, lookup, '16:9')
        self.assertIsNotNone(extra_view(p, b, lookup))
        self.assertIsNone(extra_view(p, replace(b, scale='CU'), lookup))
        self.assertIsNone(extra_view(p | {'location_variations': {'Canyon-View-Opposite': 'winter'}}, b, lookup))

    def test_what_the_zoom_cuts_is_lacked_though_the_plate_has_it(self):
        """The render takes the zoom for this lens, so the zoom's frame is the one judged."""
        plate, zoom = (refs(0.95, v, 0.825) for v in (VIEWS, (*VIEWS, 'View-Opposite-Zoom-2x')))
        p = annotated(plate)
        self.assertNotIn('extra_location', p)
        b = panel_blocking(p, None, plate.get, '16:9')
        self.assertIsNone(extra_view(p, b, plate.get))
        self.assertEqual(extra_view(p, b, zoom.get), {'ref': WIDE, 'shows': ['boulders']})
