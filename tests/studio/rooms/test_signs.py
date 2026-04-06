"""What canon.md says a place is known by: in the plan's lens, or no render; in the image, or it fails."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from lib.core.project import Project
from lib.studio.bible.bible_query import canon_signs
from lib.studio.geometry.rooms import room_plan, room_qa
from lib.studio.geometry.rooms.street_rules import distance_issues, landmark_issues
from lib.studio.geometry.views.view_geometry import unframed_signs
from lib.studio.qa.room_critic import apply_signs, normalize_room_view_qa

FIG = {'id': 'fig-tree', 'label': 'fig tree', 'x': 0.6, 'y': 0.5, 'width_x': 0.1, 'depth_y': 0.1, 'height_m': 8}
CLIFF = {'id': 'cliff', 'label': 'cliff', 'x': 0.9, 'y': 0.9, 'width_x': 0.9, 'depth_y': 0.05, 'height_m': 30}
SIGNS = [{'id': i, 'kind': 'object', 'sign': True} for i in ('fig-tree', 'cliff')]


def bank(*objects):
    return {'room_m': [70, 55], 'station': [0.5, 0.0], 'objects': list(objects), 'zones': []}


class SignTests(unittest.TestCase):
    def test_canon_features_are_the_signs(self):
        bible = {'entities': {'bank': {'ref_name': 'Bank', 'aliases': [], 'features': [
            {'id': 'fig-tree', 'refs': ['canon#001/4']}, {'id': 'path', 'refs': ['s01e001#001/3']}]}}}
        self.assertEqual(canon_signs(bible, 'Bank'), {'fig-tree'})
        self.assertEqual(canon_signs(None, 'Bank'), set())

    def test_a_sign_out_of_the_lens_or_out_of_the_plan_is_lost(self):
        self.assertEqual(unframed_signs(bank(FIG, CLIFF), SIGNS), [])  # a long cliff is held by a stretch of it
        self.assertEqual(unframed_signs(bank({**FIG, 'x': 0.95}, CLIFF), SIGNS), ['fig-tree'])
        self.assertEqual(unframed_signs(bank(CLIFF), SIGNS), ['fig-tree'])
        self.assertEqual(unframed_signs(bank(), [{'id': 'fig-tree'}]), [])  # no canon: nothing to hold

    def outdoor(self, png=False, **kw):
        with tempfile.TemporaryDirectory() as tmp:
            project = Project()
            project.ref_dir = Path(tmp)
            card = {'name': 'Bank-View-Primary', 'type': 'Outdoor', 'visual_desc': '', 'anchor_points': bank(CLIFF), 'room_vocabulary': SIGNS}
            (project.ref_dir / 'bank-view-primary.json').write_text(json.dumps(card))
            if png:
                (project.ref_dir / 'bank-view-primary.png').write_bytes(b'png')
            project.character_info = {'Bank-View-Primary': card}
            with mock.patch.object(room_qa, '_truth_step', return_value={'views': {}, 'gate': 'render'}) as step:
                out = room_qa.run_outdoor_views(project, mock.Mock(), {}, use_sketches=False, **kw)
            return step.called, out

    def test_a_plan_without_its_sign_is_not_rendered(self):
        rendered, out = self.outdoor()
        self.assertFalse(rendered)
        self.assertEqual(out['failed'], ['Bank'])
        self.assertIn('fig-tree', out['locations']['Bank']['error'])

    def test_room_plan_names_the_sign_it_lost_and_keeps_the_attempt_that_holds_most(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Project()
            project.ref_dir = Path(tmp)
            card = {'name': 'Bank-View-Primary', 'type': 'Outdoor', 'visual_desc': '', 'room_vocabulary': SIGNS}
            (project.ref_dir / 'bank-view-primary.json').write_text(json.dumps(card))
            for plans, lost in (((bank(FIG, CLIFF), bank(CLIFF)), {}), ((bank(CLIFF), bank(CLIFF)), {'Bank': ['fig-tree']})):
                with mock.patch.object(room_plan, '_generate_outdoor_anchors', side_effect=plans):
                    self.assertEqual(room_plan.run_room_plans(project, mock.Mock(), {}, force=True)['signs_lost'], lost)

    def test_an_image_made_already_or_a_person_who_lets_it_by_goes_on(self):
        self.assertTrue(self.outdoor(png=True)[0])
        self.assertTrue(self.outdoor(allow_unverified=True)[0])

    def test_an_image_without_the_sign_fails_at_any_score(self):
        nine = {'style_score': 9, 'architecture_score': 9, 'geometry_score': 9}
        for seen, status in (('not visible', 'failed'), ('partly', 'passed'), ('clear', 'passed')):
            judged = apply_signs(normalize_room_view_qa(nine), [{'object': 'fig-tree', 'seen': seen}], ['fig-tree'], 9)
            self.assertEqual(judged['status'], status, seen)
        self.assertEqual(apply_signs(normalize_room_view_qa(nine), [{'object': 'boat', 'seen': 'not visible'}], ['fig-tree'], 9)['status'], 'passed')


class DistanceTests(unittest.TestCase):
    FAR = [{'id': 'cliff', 'description': 'The opposite cliffs, about 120 m away across the strait'}]

    def test_a_cliff_120_m_away_needs_a_place_that_long(self):
        self.assertIn('120 m off', distance_issues(self.FAR, {**bank(CLIFF), 'room_m': [40, 32]})[0])
        self.assertEqual(distance_issues(self.FAR, {**bank(CLIFF), 'room_m': [132, 32]}), [])

    def test_hills_no_place_can_hold_or_plan_lacks_are_left(self):
        small = {**bank(CLIFF), 'room_m': [40, 32]}
        self.assertEqual(distance_issues([{'id': 'cliff', 'description': 'hills 900 m away'}], small), [])
        self.assertEqual(distance_issues([{**self.FAR[0], 'id': 'skyline'}], small), [])


class FarShoreTests(unittest.TestCase):
    def test_a_side_across_water_needs_no_landmarks(self):
        tower = {'id': 'far-tower', 'x': 0.02, 'y': 0.5, 'width_x': 0.02, 'depth_y': 0.02, 'height_m': 20}
        sea = {'id': 'sea-water', 'x': 0.45, 'y': 0.5, 'width_x': 0.84, 'depth_y': 1, 'height_m': 0.1}
        self.assertIn('the left side has no landmark', ' '.join(landmark_issues(bank(tower))))
        self.assertNotIn('left side', ' '.join(landmark_issues(bank(tower, sea))))
