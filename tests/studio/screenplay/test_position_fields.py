"""AI_POSITION_FIELDS: Pass 1A's place of a person as fields, their sentence written by code."""
import unittest
from unittest import mock

from lib.core.schemas import PASS1A_SCHEMA
from lib.studio.geometry.positions import seating
from lib.studio.screenwriter.passes import _pass1a_state
from lib.studio.screenwriter.position_fields import _SPOT, RULE, schema, sentence, write_positions


def spot(anchor='firing-gap', **fields):
    return {'anchor': anchor, 'object': '', 'object_relation': '', 'object_distance_m': 0, 'person': '', 'person_relation': '', 'distance_m': 0,
            'detail': '', **fields}


class LLM:
    def make_json(self, prompt, asked):
        self.prompt, self.schema = prompt, asked
        ned = {'name': 'Ned', 'spot': spot(), 'gaze_target': '[ledge-rocks]', 'chest_direction': 'toward [ledge-rocks]'}
        return {'panels': [{'panel_index': 1, 'state': {'actors': [ned, {'name': 'Munny', 'spot': spot(
            person='Ned', person_relation='behind', distance_m=0.4)}]}}]}


class PositionFieldTests(unittest.TestCase):
    def test_the_sentence_says_each_field_once(self):
        for fields, said in (
                (dict(object='[ledge-rocks]', object_relation='behind', person='Ned', person_relation='behind', distance_m=0.4),
                 'at [firing-gap], behind [ledge-rocks], 0.4 m behind Ned'),
                (dict(person='Ned', person_relation='on the left of', distance_m=0.8), "at [firing-gap], on Ned's left, 0.8 m from Ned"),
                (dict(anchor='ledge-rocks', object='ledge-rocks', object_relation='behind'), 'behind [ledge-rocks]'),
                (dict(person='Pony', person_relation='in the saddle of'), 'at [firing-gap], in the saddle of Pony'),
                (dict(person='Pony', detail='leg pinned under the pony'), 'at [firing-gap], leg pinned under the pony'),
                (dict(object='ledge-rocks', object_relation='in front of', object_distance_m=5), 'at [firing-gap], 5 m in front of [ledge-rocks]'),
                (dict(person='Ned', person_relation='behind', distance_m=0.5, detail='0.5m behind Ned at his right shoulder'),
                 'at [firing-gap], 0.5 m behind Ned, at his right shoulder'),
                (dict(person='Ned', person_relation='on the left of', detail='beside Ned'), "at [firing-gap], on Ned's left"),
                (dict(person='Ned', person_relation='behind', detail="behind Ned's rifle"), "at [firing-gap], behind Ned, behind Ned's rifle"),
                (dict(anchor='', detail='in the driver seat'), 'in the driver seat')):
            self.assertEqual(sentence(spot(**fields)), said)

    def test_a_side_is_one_the_checks_read(self):
        """Unforgiven-v3: `beside` with no side was 41 violations of NEAR_SIDE in one scene."""
        for by in _SPOT['properties']['person_relation']['enum']:
            actors = [{'name': 'Ned', 'position': 'at [firing-gap]'},
                      {'name': 'Munny', 'position': sentence(spot(person='Ned', person_relation=by, distance_m=0.8))}]
            self.assertEqual(seating.hand_issues(actors), [], by)
        self.assertEqual(seating.sides(actors[:1] + [{'name': 'Munny', 'position': sentence(
            spot(person='Ned', person_relation='on the left of'))}])['Munny', 'Ned'], -1)

    def test_a_distance_between_two_spots_is_left_to_the_spots(self):
        """Unforgiven-v3: '0.6 m from Ned' of two people at zones 1.4 m apart."""
        def said(at):
            p1a = {'panels': [{'state': {'actors': [{'name': 'Ned', 'spot': spot()}, {'name': 'Munny', 'spot': spot(
                at, person='Ned', person_relation='behind', distance_m=0.6)}]}}]}
            write_positions(p1a)
            return p1a['panels'][0]['state']['actors'][1]['position']
        self.assertEqual(said('firing-gap'), 'at [firing-gap], 0.6 m behind Ned')
        self.assertEqual(said('slump-spot'), 'at [slump-spot], behind Ned')

    def run_1a(self):
        llm = LLM()
        return llm, _pass1a_state({'panel_count': 1}, {'panels': []}, {}, {}, llm, {}, {})

    def test_on_code_writes_position(self):
        with mock.patch.dict('os.environ', {'AI_POSITION_FIELDS': '1'}):
            llm, p1a = self.run_1a()
        actor = llm.schema['properties']['panels']['items']['properties']['state']['properties']['actors']['items']
        self.assertIn('spot', actor['required'])
        self.assertNotIn('position', actor['properties'])
        self.assertIn(RULE, llm.prompt)
        self.assertEqual({'position', 'spot'} & {*p1a['panels'][0]['state']['actors'][0]}, {'position'})
        self.assertEqual(p1a['panels'][0]['state']['actors'][1]['position'], 'at [firing-gap], 0.4 m behind Ned')

    def test_off_nothing_changes(self):
        with mock.patch.dict('os.environ', {'AI_POSITION_FIELDS': ''}):
            self.assertIs(schema(), PASS1A_SCHEMA)
            self.assertNotIn(RULE, self.run_1a()[0].prompt)
