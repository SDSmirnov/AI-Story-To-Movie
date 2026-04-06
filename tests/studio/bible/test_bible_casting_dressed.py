"""Cards are dressed, dry and of their own species: Unforgiven's Davey, first seen leaping from a bed, was cast naked in the
snow, his pony with a man's face, and Ned under his horse's name."""
import json
import tempfile
import unittest
from unittest import mock
from pathlib import Path

from lib.core.project import Project
from lib.core.prompts import DRESSED, DRIVE_SIDE
from lib.studio.bible.bible_query import is_animal, undressed
from lib.studio.bible.enrichment import _ENRICH_RULES, _check_enrich, _enrich, _subject
from lib.studio.bible.name_merge import _mounts, _references
from lib.studio.bible.source_text import Chunk
from lib.studio.casting.bible_casting import (
    ALONE, _cast_entity, _cast_look_block, _forced, cast_from_bible, entity_hash, entry_prompt, face_seed, face_traits, plan,
)


def character(name, look='', role='', variants=()):
    return {'key': name.lower(), 'ref_name': name, 'type': 'Character', 'role': role, 'visual_desc': look, 'aliases': [],
            'features': [], 'refs': [], 'chapters': ['c1'], 'periods': ['T01'], 'variants': [
                {'label': label, 'description': text, 'variance': '', 'context': '',
                 'time_context': {'from': 'T01', 'to': 'T01'}} for label, text in variants]}


def bible(*entities):
    return {'periods': [{'id': 'T01', 'label': 'Day 1', 'season': 'winter'}], 'chapters': [{'id': 'c1'}],
            'entities': {e['key']: e for e in entities}}


class CastLLM:
    def __init__(self, *looks):
        self.looks = list(looks)

    def make_json(self, prompt, schema):
        return [{'name': 'Davey', 'visual_desc': self.looks.pop(0), 'video_visual_desc': ''}]


class DressedTests(unittest.TestCase):
    def cast(self, *looks):
        davey = character('Davey', 'a kid, naked')
        with tempfile.TemporaryDirectory() as tmp:
            project = Project(ref_dir=Path(tmp))
            slots = plan(bible(davey), davey, None)
            return _cast_entity(bible(davey), davey, slots, slots, 'h', '', {}, {}, CastLLM(*looks), project)

    def test_an_undressed_card_is_asked_for_again_and_never_written(self):
        self.assertEqual(self.cast('He is naked.', 'A green cotton shirt.')['written'], ['Davey'])
        self.assertEqual(self.cast('He is naked.', 'No clothing.')['failed'], ['Davey'])

    def test_every_view_of_a_car_has_its_exteriors_drive_side(self):
        """Hitchhiker: an English BMW's cards named no side, its sketches were left-hand drive."""
        car = {**character('BMW', 'a saloon'), 'type': 'Vehicle'}

        class LLM:
            def make_json(self, prompt, schema):
                assert DRIVE_SIDE in prompt and 'NUMBER PLATE' in prompt
                return [{'name': f'BMW-{v}', 'visual_desc': 'a saloon', 'video_visual_desc': '', 'drive_side': side}
                        for v, side in (('Exterior', 'rhd'), ('Interior-From-Entrance', 'lhd'), ('Interior-To-Entrance', ''))]
        with tempfile.TemporaryDirectory() as tmp:
            project = Project(ref_dir=Path(tmp))
            slots = plan(bible(car), car, None)
            _cast_entity(bible(car), car, slots, slots, 'h', '', {}, {}, LLM(), project)
            self.assertEqual([project.character_info[s.name]['drive_side'] for s in slots], ['rhd'] * 3)

    def test_an_undressed_variant_gets_no_card(self):
        bill = character('Bill', 'a coat', variants=[('unclothed-except-hat', 'hat and boots'), ('wounded', 'a torn coat')])
        self.assertEqual([s.name for s in plan(bible(bill), bill, None)], ['Bill', 'Bill-Wounded'])

    def test_a_creature_a_naked_blade_and_a_nude_heel_are_no_undress(self):
        self.assertFalse(undressed(character('Grey', role='alien creature'), 'naked grey skin'))
        self.assertFalse(undressed(character('Ann'), 'a naked blade at her hip, nude heels'))

    def test_a_person_told_with_a_creature_is_still_dressed(self):
        for person in (character('Anna', role='a girl haunted by a ghost'), character('Kate', 'a woman of 30', role='robot engineer')):
            self.assertTrue(undressed(person, 'She is naked.'), person['key'])

    def test_the_bible_and_casting_share_the_rule(self):
        self.assertIn(DRESSED, _ENRICH_RULES)
        self.assertIn(DRESSED, _cast_look_block({'type': 'Character'}, {}))

    def test_a_person_s_card_carries_no_weather(self):
        davey = character('Davey')
        self.assertIn('drawn dry and in plain light', entry_prompt(bible(davey), davey, plan(bible(davey), davey, None), {}, []))


class AnimalTests(unittest.TestCase):
    def test_an_animal_is_dealt_no_human_face(self):
        pony, fox = character('Paint-Pony', 'a chestnut coat, a halter'), character('Megan-Fox', 'a tall woman')
        ridden, owned = character('Grey-Mare', 'a grey mare ridden by the girl'), character('Hunting-Dog', "the old man's hound")
        self.assertTrue(all(map(is_animal, (pony, ridden, owned))))
        self.assertFalse(is_animal(character('Black-Cat', 'a delicate woman')))
        self.assertEqual(set(face_traits(bible(pony, fox))), {'megan-fox'})

    def test_a_man_and_his_horse_stay_apart(self):
        self.assertEqual(_mounts(['ned', 'ned-horse', 'ned-logan'], 'Ned-Logan'), ['ned-horse'])
        self.assertEqual(_mounts(['delilah', 'delilahs-horse'], 'Delilah'), ['delilahs-horse'])
        self.assertEqual(_mounts(['paint', 'paint-pony'], 'Paint-Pony'), [])


class SurvivingUndressTests(unittest.TestCase):
    """The rule came after Davey's bible entry and card: both kept passing as current."""

    def enriched(self, *answers, name='Davey'):
        with tempfile.TemporaryDirectory() as tmp:
            ref = {'id': 'c1/1', 'key': 'davey', 'period': 'T01', 'kind': 'look', 'fact': 'jumps from a bed', 'quote': '',
                   'explicit': False, 'chapter': 'c1', 'offset': None, 'origin': 'story'}
            s = _subject('davey', {'keys': ['davey'], 'ref_name': name}, {'davey': {
                'ref_name': name, 'types': {'Character': 1}, 'names': set(), 'roles': ['a cowboy'], 'setup_roles': []}},
                [ref], [{'id': 'T01', 'label': 'Day 1'}])
            asked = []

            class LLM:
                def make_json(self, prompt, schema):
                    asked.append(prompt)
                    return {'visual_desc': answers[len(asked) - 1], 'features': [], 'variants': [], 'conflicts': []}
            looks = [_enrich(s, [{'id': 'T01', 'label': 'Day 1'}], {}, LLM(), Path(tmp), False)['visual_desc'] for _ in range(2)]
            return looks, len(asked)

    def test_an_undressed_bible_look_is_asked_for_again_and_the_answer_kept(self):
        self.assertEqual(self.enriched('A naked kid.', 'A kid in a green shirt.'), (['A kid in a green shirt.'] * 2, 2))
        self.assertEqual(self.enriched('A kid in a coat.'), (['A kid in a coat.'] * 2, 1))
        self.assertEqual(self.enriched('A naked woman.', 'A woman in a coat.', name='Megan-Fox')[1], 2)
        self.assertEqual(self.enriched('A naked red cub.', name='Fox')[1], 1)

    def test_a_card_drawn_undressed_is_not_current(self):
        davey = character('Davey', 'a kid')
        for look, written in (('He is naked.', ['Davey']), ('A green shirt.', [])):
            with tempfile.TemporaryDirectory() as tmp:
                face = face_traits(bible(davey)).get('davey', '')
                (Path(tmp) / 'davey.json').write_text(json.dumps({
                    'name': 'Davey', 'type': 'Character', 'bible_key': 'davey', 'visual_desc': look,
                    'bible_hash': entity_hash(davey, face), 'bible_face': face, 'bible_face_seed': face_seed()}))
                with mock.patch('lib.studio.casting.bible_casting.needs_ref', return_value=True), \
                        mock.patch('lib.studio.casting.bible_casting.chapter_texts', return_value={}):
                    done = cast_from_bible(bible(davey), None, {}, CastLLM('A green shirt.'), Project(ref_dir=Path(tmp)))
                self.assertEqual(done['written'], written)

    def test_a_card_of_a_look_the_bible_dropped_is_reported(self):
        davey = character('Davey', 'a kid', variants=[('wounded', 'a torn shirt')])
        with tempfile.TemporaryDirectory() as tmp:
            for label in ('wounded', 'pinned'):
                (Path(tmp) / f'davey-{label}.json').write_text(json.dumps({
                    'name': f'Davey-{label.title()}', 'type': 'Character', 'bible_key': 'davey', 'bible_variant': label}))
            with mock.patch('lib.studio.casting.bible_casting.needs_ref', return_value=True), \
                    mock.patch('lib.studio.casting.bible_casting.chapter_texts', return_value={}):
                done = cast_from_bible(bible(davey), None, {}, CastLLM(*['A shirt.'] * 4), Project(ref_dir=Path(tmp)))
        self.assertEqual(done['orphans'], ['Davey-Pinned'])


class RoleTests(unittest.TestCase):
    def test_a_role_is_the_storys_under_the_persons_own_name(self):
        """Unforgiven: Davey-Bunting's role was 'dead body', of a merged name; Ned's 'rider', of a setup note."""
        cand = lambda name, roles, notes=(): {'ref_name': name, 'types': {'Character': 1}, 'names': set(), 'roles': list(roles),
                                              'setup_roles': list(notes)}
        ref = {'id': 'c1/1', 'key': 'davey', 'period': 'T01', 'kind': 'look', 'fact': 'x', 'quote': '', 'explicit': False,
               'origin': 'story', 'chapter': 'c1', 'offset': None}
        role = lambda cands: _subject('davey', {'keys': list(cands), 'ref_name': 'Davey'}, cands, [ref], [{'id': 'T01', 'label': ''}]).role
        self.assertEqual(role({'body': cand('Body', ['dead body']), 'davey': cand('Davey', ['a cowboy'], ['rider'])}),
                         'a cowboy / dead body')
        self.assertEqual(role({'davey': cand('Davey', [], ['rider'])}), 'rider')
        story, note = Chunk('c1#001', 'c1', 0, 'Davey rode in.'), Chunk('c1@setup#001', 'c1', 0, 'Davey.', setup=True)
        said = lambda role: {'entities': [{'ref_name': 'Davey', 'type': 'Character', 'role': role, 'names': [], 'facts': []}]}
        _, cands = _references([note, story], {story.id: said('a cowboy'), note.id: said('rider')}, {story.id: 'T01', note.id: 'T01'})
        self.assertEqual((cands['davey']['roles'], cands['davey']['setup_roles']), (['a cowboy'], ['rider']))


class AloneTests(unittest.TestCase):
    def test_a_card_shows_nobody_and_nothing_else(self):
        davey = character('Davey', 'a kid')
        self.assertIn(ALONE, entry_prompt(bible(davey), davey, plan(bible(davey), davey, None), {}, []))


class VariantChainTests(unittest.TestCase):
    def setUp(self):
        self.davey = character('Davey', 'a kid', variants=[('shot', 'Blood.'), ('nude', 'Naked.'), ('limping', 'Blood, a splint.')])
        shot, nude, limping = self.davey['variants']
        nude['parent_variant'], limping['parent_variant'] = 'shot', 'nude'

    def limping(self, refs=None, **periods):
        story = bible(self.davey)
        story['periods'].append({'id': 'T02', 'label': 'Day 2'})
        for v in self.davey['variants']:
            v['time_context'] = dict.fromkeys(('from', 'to'), periods.get(v['label'], 'T01'))
        slots = plan(story, self.davey, frozenset({1}) if periods else None)
        slot = next(s for s in slots if s.variant == 'limping')
        self.assertIn('It adds to variant nude', entry_prompt(story, self.davey, [slot], {}, []))
        return _forced(self.davey, slot, slots, {}, {}, 'h', refs or {})

    def test_a_card_is_drawn_from_the_base_and_the_nearest_look_that_is_cast(self):
        card = self.limping()  # the undressed look between them has no card
        self.assertEqual((card['style_reference'], card['parent_variant']), ('Davey', 'Davey-Shot'))

    def test_a_look_of_an_earlier_chapter_is_a_parent_only_when_its_card_exists(self):
        self.assertEqual(self.limping(limping='T02')['parent_variant'], '')
        old = {'Davey-Hit': {'bible_key': 'davey', 'bible_variant': 'shot'}, 'Ned-Hit': {'bible_key': 'ned', 'bible_variant': 'nude'}}
        self.assertEqual(self.limping(old, limping='T02')['parent_variant'], 'Davey-Hit')

    def test_the_bible_keeps_only_a_parent_listed_before(self):
        look = lambda label, parent: {'label': label, 'parent_variant': parent, 'description': 'x'}
        got = _check_enrich('Davey', {'variants': [look('Shot', 'Limping'), look('Limping', 'Shot'), look('Healed', '')]}, [],
                            {'T01': 0}, 'T01', 'T01')
        self.assertEqual([v.get('parent_variant') for v in got['variants']], [None, 'shot', None])
