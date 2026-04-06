"""A design card (a race's shared body) is the reference of every character of that kind, and never a character itself."""
import json
import tempfile
import unittest
from pathlib import Path

from lib.core.project import Project
from lib.studio.artist.catalog import generate_single_reference
from lib.studio.bible.bible_query import design_of
from lib.studio.casting.bible_casting import cast_from_bible, entity_hash, plan
from tests.studio.bible.test_bible_casting import CastLLM

GANAE = {'name': 'Ganae', 'type': 'Character', 'design': True, 'visual_desc': 'two amber eyes on a low dome head'}


def entity(name, look, role=''):
    return {'key': name.lower(), 'ref_name': name, 'type': 'Character', 'role': role, 'aliases': [], 'chapters': ['c1', 'c2'],
            'periods': ['T01'], 'refs': [], 'visual_desc': look, 'features': [], 'variants': [], 'setting': ''}


class DesignCardTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Project()
        self.project.ref_dir, self.project.bible_dir, self.project.max_workers = Path(tmp.name), Path(tmp.name) / 'bible', 1
        people = [entity('Yoal', 'Yoal is a Ganae historian'), entity('Monster', 'a slim man', 'confronts the Ganae')]
        self.bible = {'entities': {e['key']: e for e in people}, 'chapters': [],
                      'periods': [{'id': 'T01', 'label': 'now'}], 'complexes': {}}

    def write_design(self, **change):
        (self.project.ref_dir / 'ganae.json').write_text(json.dumps(GANAE | change))

    def cast(self):
        llm = CastLLM()
        return cast_from_bible(self.bible, None, {}, llm, self.project)['written'], llm.prompts

    def test_the_kind_is_read_from_the_look_else_the_role(self):
        for e, kind in ((entity('Yoal', 'a Ganae historian'), GANAE), (entity('Mayad', '', 'Ganae vice-captain'), GANAE),
                        (entity('Monster', 'a slim man', 'confronts the Ganae'), {}), (entity('Anna', 'a woman who serves the Ganae'), {}),
                        ({**entity('Ship', 'a Ganae starship'), 'type': 'Vehicle'}, {})):
            self.assertEqual(design_of(e, {'Ganae': GANAE}), kind, e['ref_name'])

    def test_members_are_cast_from_the_design_and_others_are_not(self):
        self.write_design()
        _, prompts = self.cast()
        info = self.project.character_info
        self.assertEqual((info['Yoal']['style_reference'], info['Monster']['style_reference']), ('Ganae', ''))
        self.assertEqual([GANAE['visual_desc'] in p for p in prompts], [True, False])

    def test_a_new_or_changed_design_recasts_its_members_alone(self):
        self.assertEqual(self.cast()[0], ['Yoal', 'Monster'])
        self.write_design()
        self.assertEqual(self.cast()[0], ['Yoal'])
        self.assertEqual(self.cast()[0], [])
        self.write_design(visual_desc='three eyes')
        self.assertEqual(self.cast()[0], ['Yoal'])

    def test_a_creature_kind_goes_bare_and_a_human_one_does_not(self):
        burning = {'label': 'burning', 'description': 'in blue flame, no clothing', 'variance': '', 'context': '',
                   'time_context': {'from': 'T01', 'to': 'T01'}}
        for kind, looks in (('an alien race', ['Enash', 'Enash-Burning']), ('androids, each a woman of 30', ['Enash'])):
            enash = entity('Enash', 'a Ganae meteorologist') | {'variants': [burning], 'design': GANAE | {'logline_subject_info': kind}}
            self.assertEqual([s.name for s in plan(self.bible, enash, None)], looks)

    def test_a_design_is_no_character_and_no_casting_writes_over_it(self):
        """A bible that lists the race itself as an entity replaced its hand-written card."""
        self.write_design()
        self.bible['entities']['ganae'] = entity('Ganae', 'the Ganae, a race')
        self.assertEqual(self.cast()[0], ['Yoal', 'Monster'])
        generate_single_reference({'name': 'ganae', 'visual_desc': 'x'}, '', {}, self.project)
        self.assertNotIn('Ganae', self.project.character_info)
        self.assertEqual(json.loads((self.project.ref_dir / 'ganae.json').read_text()), GANAE)

    def test_without_a_design_no_hash_changes(self):
        yoal = self.bible['entities']['yoal']
        self.assertEqual(entity_hash(yoal, 'f'), entity_hash(yoal | {'design': {}}, 'f'))
