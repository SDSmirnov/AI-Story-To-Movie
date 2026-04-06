"""Riflemen on a ledge: behind their rock is on the ledge, and what they watch elsewhere is out over the drop."""
import unittest
from unittest import mock

from lib.studio.geometry.blocking import room_blocking
from lib.studio.geometry.blocking.blocking import project
from lib.studio.geometry.blocking.people_lines import _cover
from lib.studio.geometry.blocking.room_blocking import panel_blocking
from lib.studio.geometry.positions.positions import resolve
from lib.studio.geometry.rooms.raised_stations import over_the_drop
from lib.studio.geometry.rooms.room_geometry import rebased
from lib.studio.geometry.rooms.room_sketch import view_lens_m
from lib.studio.geometry.views.view_geometry import LEDGE_OUT_M, ledge_station, view_camera
from tests.support import placement_actor as actor, placement_panel as panel

LEDGE = rebased({'room_m': [40, 60], 'room_height_m': 25, 'station': [0.5, 0.05], 'station_level_m': 15, 'zones': [], 'objects': [
    {'id': 'ledge-floor', 'x': 0.5, 'y': 0.1, 'z': 0, 'width_x': 0.85, 'depth_y': 0.2, 'height_m': 0.05, 'level': 'station'},
    {'id': 'firing-rock', 'x': 0.5, 'y': 0.18, 'z': 0, 'width_x': 0.08, 'depth_y': 0.03, 'height_m': 0.7,
     'facing_degrees_y': 0, 'level': 'station'},
    {'id': 'canyon-floor', 'x': 0.5, 'y': 0.5, 'z': 0, 'width_x': 1, 'depth_y': 1, 'height_m': 0.05, 'level': 'ground'}]})

FULL = {**LEDGE, 'station': [0.5, 0.25], 'objects': [
    {**o, 'y': 0.5, 'depth_y': 1.0} if o['id'] == 'ledge-floor' else o for o in LEDGE['objects']]}


def looking(gaze, *args, **kw):
    return {**actor(*args, **kw), 'gaze_target': gaze}


class LedgeTests(unittest.TestCase):
    def test_behind_the_rock_at_the_edge_is_on_the_ledge(self):
        for facing in (0, 180):
            objects = [{**o, 'facing_degrees_y': facing} if o['id'] == 'firing-rock' else o for o in LEDGE['objects']]
            for relation in ('at', 'behind'):
                ned = resolve(panel(actor('Ned', 'firing-rock', relation)), {**LEDGE, 'objects': objects})['Ned']
                self.assertLess(ned.y * 60, 0.18 * 60, (facing, relation))

    def test_a_look_at_the_other_place_goes_out_over_the_drop(self):
        men = resolve(panel(looking('toward [canyon-trail]', 'Ned', 'firing-rock', 'behind'),
                            looking('toward [canyon-trail]', 'Munny', target='Ned', relation='behind'),
                            looking('Ned', 'Kid', target='Ned', relation='left-of')), LEDGE)
        self.assertEqual([round(men[n].facing_deg) for n in ('Ned', 'Munny')], [180, 180])
        self.assertLess(men['Munny'].y, men['Ned'].y)
        self.assertNotEqual(round(men['Kid'].facing_deg), 180)  # a person looked at wins

    def test_a_look_at_someone_in_the_other_place_goes_there_too(self):
        """Unforgiven-v3: Ned, aiming at Davey down in the canyon, sat with his back to it."""
        def faces(gaze, **state):
            men = panel(looking(gaze, 'Ned', 'firing-gap', 'at'))
            men['state'] |= state
            return round(resolve(men, {**FULL, 'zones': [{'id': 'firing-gap', 'x': 0.5, 'y': 0.81}]})['Ned'].facing_deg)
        for gaze in ('Davey-Bunting', 'toward Davey', 'box-canyon-zone-branding-fire', 'toward box-canyon-zone-branding-fire'):
            self.assertEqual(faces(gaze), 180, gaze)
        for gaze in ('Spencer-Rifle', 'spencer-rifle'):
            self.assertNotEqual(faces(gaze, props=[{'name': 'Spencer-Rifle'}]), 180, gaze)
        self.assertNotEqual(faces('his shaking hand'), 180)

    def test_a_floor_that_fills_its_place_drops_where_its_primary_view_looks(self):
        self.assertEqual(over_the_drop(FULL), (0.0, 1.0))
        self.assertIsNone(over_the_drop({**FULL, 'station': [0.5, 0.5]}))

    def test_a_roof_with_the_drop_all_round_has_no_such_way(self):
        self.assertEqual(over_the_drop(LEDGE), (0.0, 1.0))
        roof = [{**o, 'y': 0.5} if o['id'] == 'ledge-floor' else o for o in LEDGE['objects']]
        self.assertIsNone(over_the_drop({**LEDGE, 'station': [0.5, 0.5], 'objects': roof}))
        self.assertIsNone(over_the_drop({**LEDGE, 'station_level_m': None}))


STANDS = {'View-Primary': (20, 3), 'View-Opposite': (20, 18), 'View-Ortho-Primary': (11.5, 6), 'View-Ortho-Opposite': (28.5, 6)}


class LedgeViewTests(unittest.TestCase):
    def test_the_reverse_view_stands_out_over_the_drop(self):
        """Unforgiven's Boulders: turned in place, the view had the firing rock behind it and the riflemen no cover."""
        for view, spot in STANDS.items():
            x, y, *_ = view_camera(view, LEDGE)
            self.assertEqual((round(x * 40, 1), round(y * 60, 1)), spot, view)

    def test_the_sketch_stands_where_the_view_does_past_a_place_its_floor_fills(self):
        """Unforgiven-v3: held at the place's edge, the reverse view had the cover boulders behind its lens."""
        _, y, _ = view_lens_m('View-Opposite', FULL, 25)
        self.assertEqual(round(y, 2), 60 + LEDGE_OUT_M)
        self.assertAlmostEqual(y / 60, view_camera('View-Opposite', FULL)[1])

    def test_a_station_set_by_hand_wins(self):
        self.assertEqual(view_camera('View-Opposite', {**LEDGE, 'custom_stations': {'View-Opposite': [0.5, 0.2, 0, -1]}})[:2], (0.5, 0.2))

    def test_a_roof_keeps_its_own_cameras(self):
        roof = [{**o, 'id': 'house-roof'} if o['id'] == 'ledge-floor' else o for o in LEDGE['objects']]
        self.assertIsNone(ledge_station(0, -1, {**LEDGE, 'objects': roof}))


class HiddenFocusTests(unittest.TestCase):
    """Unforgiven-v3 S1P4: a camera 'at [far-wall]' filmed the boulders, the shot pony down past them."""
    def shot(self, y, stored='View-Opposite'):
        yard = rebased({'room_m': [40, 100], 'room_height_m': 25, 'zones': [], 'objects': [
            {'id': 'far-wall', 'x': 0.5, 'y': 0.95, 'z': 0, 'width_x': 1.0, 'depth_y': 0.1, 'height_m': 20, 'placement': 'floor'},
            *({'id': f'wall-{x}', 'x': x, 'y': 0.5, 'z': 0, 'width_x': 0.1, 'depth_y': 1.0, 'height_m': 25, 'placement': 'floor'} for x in (0.05, 0.95)),
            {'id': 'post', 'x': 0.5, 'y': 0.57, 'z': 0, 'width_x': 0.01, 'depth_y': 0.004, 'height_m': 1, 'placement': 'floor'},
            {'id': 'hay', 'x': 0.52, 'y': 0.78, 'z': 0, 'width_x': 0.01, 'depth_y': 0.004, 'height_m': 0.3, 'placement': 'floor'},
            {'id': 'boulders', 'x': 0.5, 'y': y, 'z': 0, 'width_x': 0.15, 'depth_y': 0.03, 'height_m': 2.2, 'placement': 'floor'}]})
        refs = {f'Yard-{v}': {'type': 'Outdoor', **({'anchor_points': yard} if v == 'View-Primary' else {})} for v in STANDS}
        men = panel({**looking('[far-wall]', 'Ned', 'post', 'at'), 'in_frame': True},  # nearer the lens nothing is cut away
                    {**looking('[far-wall]', 'Calf', 'hay', 'at'), 'in_frame': True})
        men |= {'location_references': [f'Yard-{stored}'], 'scale': 'WS', 'camera_position': 'at far-wall', 'camera_anchor': 'far-wall',
                'drama_requirements': {'shot_scale': 'WS', 'focus_priority': {'primary_target': 'Ned'}}}
        return panel_blocking(men, None, refs.get, '16:9')

    def test_a_camera_with_its_focus_behind_a_rock_gives_way_to_the_views_own(self):
        with mock.patch.object(room_blocking, 'usable_views', return_value=[]):
            b = self.shot(0.72)
        self.assertLess(b.camera.position[1], 82)
        self.assertIn('Ned', b.framed)

    def test_the_view_an_earlier_run_stored_does_not_keep_itself(self):
        """Unforgiven-v3 S1P5: the wide view, stored once, was taken for the asked one's own camera."""
        for stored in ('View-Opposite', 'View-Primary-Opposite-Ortho-Wide', 'View-Primary'):
            self.assertEqual(self.shot(0.72, stored).suffix, 'View-Ortho-Primary', stored)

    def test_else_to_the_view_that_sees_them_and_keeps_the_others(self):
        """Unforgiven S3P11: Davey, dying behind the boulders, filmed from the side they hide him from."""
        b = self.shot(0.62)
        self.assertEqual((b.suffix, b.asked, b.framed), ('View-Ortho-Primary', 'View-Opposite', {'Ned', 'Calf'}))
        self.assertEqual(b.turned, 'hides Ned behind boulders')

    def test_one_that_sees_them_or_that_no_other_betters_stays(self):
        self.assertGreater(self.shot(0.2).camera.position[1], 90)
        with mock.patch.object(room_blocking, 'usable_views', return_value=[]):
            self.assertGreater(self.shot(0.62).camera.position[1], 90)


class CoverTests(unittest.TestCase):
    """Unforgiven S1P4, S1P5: men behind a rock drawn in the open, the rock a sliver under the frame and in no line."""
    def shot(self, view, scale='WS'):
        rocky = {**LEDGE, 'objects': [{**o, 'placement': 'floor', **({'height_m': 0.9} if o['id'] == 'firing-rock' else {})} for o in LEDGE['objects']]}
        refs = {f'Ledge-{v}': {'type': 'Outdoor', **({'anchor_points': rocky} if v == 'View-Primary' else {})} for v in STANDS}
        men = panel({**looking('toward [canyon-trail]', 'Ned', 'firing-rock', 'behind', posture='crouching'), 'in_frame': True})
        men |= {'location_references': [f'Ledge-{view}'], 'scale': scale, 'camera_position': 'front of Ned', 'drama_requirements': {'shot_scale': scale, 'focus_priority': {'primary_target': 'Ned'}}}
        b = panel_blocking(men, None, refs.get, '16:9')
        return b, _cover(b, b.poses['Ned'])

    def test_what_hides_them_from_the_lens_is_said_and_in_frame(self):
        b, line = self.shot('View-Opposite')
        self.assertIn('behind [firing-rock], which stands before them', line)
        self.assertTrue(0 < project(b.camera, (20, 0.18 * 60, 0.35))[1] < 1)

    def test_from_the_side_the_rock_is_right_before_them(self):
        self.assertIn('close behind [firing-rock]', self.shot('View-Ortho-Opposite', 'MS')[1])
