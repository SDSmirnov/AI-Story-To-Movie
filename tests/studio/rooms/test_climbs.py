"""A mirrored bank: the way its path climbs is stated to the painter, asked of the judge, and a view sees a landmark."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from lib.core.project import Project
from lib.studio.geometry.rooms import room_sketch
from lib.studio.geometry.rooms.view_judging import unsketched_views
from lib.studio.geometry.views.anchor_prompt import _anchor_visibility_block, climbs
from lib.studio.geometry.views.view_geometry import landmark_station, walled
from lib.studio.qa.room_critic import PLATE_OPENING_OFF, PLATE_PASS, apply_climbs, apply_openings, normalize_room_view_qa

STEPS = [{'type': 'box', 'x': 3.5 - i, 'y': 0, 'z': 0, 'h': 0.5 * (i + 1), 'w': 1, 'd': 1.4} for i in range(8)]
PATH = {'id': 'slope-path', 'label': 'rocky path', 'x': 0.9, 'y': 0.5, 'z': 0.1, 'width_x': 0.02, 'depth_y': 0.18,
        'height_m': 4, 'facing_degrees_y': 270, 'custom_shape': {'shape': 'stepped hillside', 'dims_m': [8, 1.4, 4], 'operations': STEPS}}
STAIRS = {'id': 'stairs', 'label': 'stone staircase', 'x': 0.5, 'y': 0.6, 'width_x': 0.03, 'depth_y': 0.1, 'height_m': 3, 'facing_degrees_y': 0}
SEA = {'id': 'sea', 'label': 'sea water', 'x': 0.43, 'y': 0.5, 'width_x': 0.86, 'depth_y': 1, 'height_m': 0.1}
ROCK = {'id': 'scree', 'label': 'boulder', 'x': 0.93, 'y': 0.05, 'width_x': 0.03, 'depth_y': 0.05, 'height_m': 2}


def place(*objects):
    return {'room_m': [130, 45], 'station': [0.5, 0.0], 'objects': list(objects), 'zones': []}


class ClimbTests(unittest.TestCase):
    def test_a_stepped_path_climbs_the_other_way_from_the_other_side(self):
        """Oldie: seen from the water the path always goes up to the left; the sketchless view had it mirrored."""
        self.assertEqual([climbs(place(PATH), v)['slope-path'] for v in ('View-Ortho-Primary', 'View-Ortho-Opposite', 'View-Primary')],
                         ['image-left', 'image-right', 'away from the camera'])

    def test_a_staircase_climbs_from_its_foot(self):
        self.assertEqual(climbs(place(STAIRS), 'View-Primary'), {'stairs': 'away from the camera'})
        self.assertEqual(climbs(place({**STAIRS, 'facing_degrees_y': 90}), 'View-Primary'), {'stairs': 'image-left'})

    def test_what_climbs_nowhere_is_not_listed(self):
        flat = {**PATH, 'custom_shape': {**PATH['custom_shape'], 'operations': [{**op, 'h': 1} for op in STEPS]}}
        peak = {**PATH, 'custom_shape': {**PATH['custom_shape'], 'operations': [{**op, 'h': 4 - abs(3.5 - i)} for i, op in enumerate(STEPS)]}}
        for objects in ((flat,), (peak,), (ROCK, SEA)):
            self.assertEqual(climbs(place(*objects), 'View-Ortho-Primary'), {})

    def test_a_thing_nobody_walks_up_is_no_climb(self):
        for name in ('stove', 'right-facade-dark-brick'):
            self.assertEqual(climbs(place({**PATH, 'id': name, 'label': name}), 'View-Ortho-Primary'), {})

    def test_the_painter_reads_the_way(self):
        self.assertIn('it goes UP to image-left', _anchor_visibility_block(place(PATH), 'View-Ortho-Primary'))


class ClimbGateTests(unittest.TestCase):
    def judged(self, up):
        nine = {'style_score': 9, 'architecture_score': 9, 'geometry_score': 9}
        return apply_climbs(normalize_room_view_qa(nine), [{'object': 'slope-path', 'up': up}], {'slope-path': 'image-left'}, 9)

    def test_a_mirrored_climb_fails_a_view_scored_nine(self):
        found = self.judged('image-right')
        self.assertEqual((found['status'], found['action']), ('failed', 'regenerate_with_instructions'))
        self.assertIn('UP image-left', found['regeneration_prompt'])

    def test_the_right_way_a_slant_or_steps_out_of_sight_pass(self):
        for up in ('image-left', 'away from the camera', 'not visible'):
            self.assertEqual(self.judged(up)['status'], 'passed', up)


class OpeningGateTests(unittest.TestCase):
    CAVE = {'id': 'cave-mouth', 'label': 'cave arch', 'x': 0.97, 'y': 0.6, 'z': 0.1, 'width_x': 0.02, 'depth_y': 0.1,
            'height_m': 3, 'facing_degrees_y': 270, 'opens': 'none', 'placement': 'wall'}

    def test_only_an_opening_in_frame_outdoors_is_asked_for(self):
        seen = lambda **cave: room_sketch.openings({**place({**self.CAVE, **cave}, ROCK, SEA), 'room_height_m': 35}, 'View-Ortho-Primary')['cave-mouth']
        (x, y), (x2, y2) = seen(), seen(y=0.4, z=0.2)  # as seen from the water the near end is at the right
        self.assertTrue(x < 0.5 < x2 and y2 < y)
        self.assertEqual(room_sketch.openings(place(self.CAVE, ROCK), 'View-Ortho-Opposite'), {})
        self.assertEqual(room_sketch.openings(place(ROCK), 'View-Ortho-Primary'), {})
        self.assertEqual(room_sketch.openings(place(self.CAVE), 'View-From-Entrance'), {})

    def judged(self, **seen):
        nine = {'style_score': 9, 'architecture_score': 9, 'geometry_score': 9}
        return apply_openings(normalize_room_view_qa(nine), [{'object': 'cave-mouth', 'visible': True, 'img_x': 0.32, 'img_y': 0.1, **seen}],
                              {'cave-mouth': (0.32, 0.1)}, 9)

    def test_a_cave_drawn_aside_or_lower_fails_a_view_scored_nine(self):
        for seen in ({'img_x': 0.48}, {'img_y': 0.33}):
            found = self.judged(**seen)
            self.assertEqual((found['status'], found['action']), ('failed', 'regenerate_with_instructions'), seen)
            self.assertIn('img_x 0.32, img_y 0.10', found['regeneration_prompt'])

    def test_a_plate_may_have_it_a_little_off_not_on_the_other_side(self):
        nine = normalize_room_view_qa({'style_score': 9, 'architecture_score': 9, 'geometry_score': 9})
        for x, status in ((0.45, 'passed'), (0.7, 'failed')):
            seen = [{'object': 'cave-mouth', 'visible': True, 'img_x': x, 'img_y': 0.1}]
            self.assertEqual(apply_openings(dict(nine), seen, {'cave-mouth': (0.32, 0.1)}, PLATE_PASS, PLATE_OPENING_OFF)['status'], status)

    def test_one_in_its_place_or_unseen_passes(self):
        for seen in ({}, {'img_x': 0.4}, {'visible': False, 'img_x': 0, 'img_y': 0}, {'img_x': 48}):
            self.assertEqual(self.judged(**seen)['status'], 'passed', seen)


class LandmarkStationTests(unittest.TestCase):
    def test_a_view_of_bare_water_moves_to_see_the_bank(self):
        x, _, fdx, fdy = landmark_station('View-Opposite', place(SEA, ROCK, PATH))
        self.assertGreater(x, 0.7)
        self.assertEqual((fdx, fdy), (0.0, -1.0))

    def test_it_moves_no_farther_than_it_must_from_the_station_the_people_gave_it(self):
        crag = {**ROCK, 'id': 'crag', 'x': 0.07}
        for by, side in ((0.2, 'left'), (0.8, 'right')):
            x, *_ = landmark_station('View-Opposite', {**place(SEA, ROCK, crag), 'custom_stations': {'View-Opposite': [by, 0.5, 0.0, -1.0]}})
            self.assertEqual('left' if x < 0.5 else 'right', side)

    def test_a_view_from_behind_the_cliff_that_lines_the_shore_steps_out_before_it(self):
        wall = {'id': 'rock-wall', 'label': 'cliff', 'x': 0.97, 'y': 0.5, 'width_x': 0.02, 'depth_y': 1, 'height_m': 28}
        bank = place(SEA, {**ROCK, 'x': 0.5}, wall)
        self.assertTrue(walled('View-Ortho-Opposite', bank))
        self.assertFalse(walled('View-Ortho-Primary', bank))
        self.assertLess(landmark_station('View-Ortho-Opposite', bank)[0], 0.96)

    def test_a_rock_at_the_side_of_the_lens_or_farther_off_is_no_wall(self):
        side = {**ROCK, 'x': 0.955, 'y': 0.3, 'width_x': 0.03, 'depth_y': 0.1}
        far = {**ROCK, 'x': 0.9, 'y': 0.5, 'width_x': 0.02, 'depth_y': 1}
        for rock in (side, far):
            self.assertFalse(walled('View-Ortho-Opposite', place(rock)), rock)

    def test_a_place_with_no_landmark_has_no_such_station(self):
        self.assertIsNone(landmark_station('View-Opposite', place(SEA)))

    def sketch(self, rendered=False, by_hand=None):
        with tempfile.TemporaryDirectory() as tmp:
            project = Project()
            project.ref_dir = Path(tmp)
            anchors = place(SEA, ROCK, PATH) | ({'custom_stations': {'View-Opposite': by_hand}} if by_hand else {})
            truth = project.ref_dir / 'strait-view-primary.json'
            truth.write_text(json.dumps({'name': 'Strait-View-Primary', 'type': 'Outdoor', 'visual_desc': '', 'anchor_points': anchors}))
            (project.ref_dir / 'strait-view-opposite.json').write_text(json.dumps({'name': 'Strait-View-Opposite', 'type': 'Outdoor'}))
            if rendered:
                (project.ref_dir / 'strait-view-opposite.png').write_bytes(b'png')

            def fake(spec_path, meta_path):
                spec = json.loads(spec_path.read_text())
                for out in spec['outputs']:
                    Path(out).write_bytes(b'sketch')
                meta_path.write_text(json.dumps(room_sketch._view_meta(spec)))

            with mock.patch.object(room_sketch, '_render_views', side_effect=fake):
                drawn = room_sketch.render_sketches(project, {})
            saved = json.loads(truth.read_text())['anchor_points'].get('custom_stations') or {}
            return 'Strait-View-Opposite' in drawn, saved.get('View-Opposite'), unsketched_views(project, ['Strait-View-Opposite'])

    def test_the_sketch_pass_moves_it_and_saves_the_station(self):
        drawn, station, unseen = self.sketch()
        self.assertTrue(drawn and station)
        self.assertEqual(unseen, [])

    def test_a_rendered_view_keeps_its_camera_and_is_shown_to_a_person(self):
        self.assertEqual(self.sketch(rendered=True), (False, None, ['Strait-View-Opposite']))

    def test_a_station_set_by_hand_stays(self):
        self.assertEqual(self.sketch(by_hand=[0.4, 0.5, 0.0, -1.0])[:2], (False, [0.4, 0.5, 0.0, -1.0]))
