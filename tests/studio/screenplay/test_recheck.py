"""check-screenplay: a panel edited by hand meets the same checks as one the model wrote."""
import unittest
from unittest import mock

from lib.studio.continuity.ledger import Issue
from lib.studio.screenwriter import recheck
from lib.studio.screenwriter.recheck import scene_issues


def scene(sid, motion, sail='sail set'):
    actors = [{'name': n, 'in_frame': True, 'motion_action': ''} for n in ('Ann', 'Bob')]
    return {'scene_id': sid, 'panels': [
        {'panel_index': i, 'duration': 8, 'scale': scale, 'references': ['Ann', 'Bob'], 'motion_prompt': motion, 'dialogue': 'Ann: “Стой!”',
         'state': {'place': 'Yard', 'actors': actors, 'props': [{'name': 'Boat', 'condition': c}]}}
        for i, scale, c in ((1, 'MS', 'sail set'), (2, 'CU', sail))]}


REFS = {'Ann': {'type': 'Character'}, 'Bob': {'type': 'Character'}}


class RecheckTests(unittest.TestCase):
    def found(self, story, i=0):
        return [str(x) for x in scene_issues(story, i, REFS, '16:9')]

    def test_a_listener_whose_mouth_opens_is_found(self):
        self.assertTrue(any('Bob' in x and 'lips' in x for x in self.found([scene(1, "Bob opens his mouth.")])))
        self.assertFalse(any('lips' in x for x in self.found([scene(1, 'Bob blinks.')])))

    def test_a_gang_staged_as_one_actor_is_found(self):
        member = {'type': 'Character', 'gang': {'names': ['Bob'], 'crowd': False}}
        found = scene_issues([scene(1, 'Bob blinks.')], 0, {'Ann': REFS['Ann'], 'Rob': member, 'Tob': member}, '16:9')
        self.assertTrue(any('Rob' in str(x) for x in found))

    def test_a_finding_about_the_whole_scene_stands_before_those_of_its_panels(self):
        """Hitchhiker: 'S3 scene: 6 panels on 2 scale(s)' beside a panel's finding crashed the check."""
        with mock.patch.object(recheck.lint, 'scale_issues', return_value=[Issue(1, 2, '', 'late'), Issue(1, 'scene', '', 'whole')]):
            found = [x.message for x in scene_issues([scene(1, 'Bob blinks.')], 0, REFS, '16:9')]
        self.assertLess(found.index('whole'), found.index('late'))

    def test_a_sail_changed_by_hand_is_found_in_its_own_scene_only(self):
        story = [scene(1, 'Ann waits.', sail='sail furled'), scene(2, 'Ann waits.')]
        self.assertTrue(any('sail furled' in x for x in self.found(story)))
        self.assertFalse(any(x.startswith('S1') for x in self.found(story, 1)))
