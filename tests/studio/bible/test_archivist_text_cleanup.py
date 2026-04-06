"""Archivist text cleanup behavior."""
import unittest
from lib.studio.bible.enrichment import _drop_bleed, _said, _undumped, _well_formed
from tests.support import placement_actor as actor


CHAIR = {'anchor': 'operator-chair', 'relation': 'on', 'posture': 'seated'}


def chen(gaze='', **extra):
    a = actor('Chen', gaze=gaze, posture='seated', position='seated on [operator-chair] facing the desk', **extra)
    a['placement'] = {**a['placement'], **CHAIR}
    return a


class BibleTextTests(unittest.TestCase):
    DUMP = ('A two-meter robot crab of burnt clay. Features: body-shell (applies_from: T01, refs: [s01e001#001/52]); '
            'Variants: [{"label":"burning","time_context":{"from":"T01"}}]. Conflicts: [].')

    def test_a_dump_of_the_answer_is_cut_from_the_look(self):
        self.assertEqual(_undumped('Krab', self.DUMP), 'A two-meter robot crab of burnt clay.')
        self.assertEqual(_undumped('x', 'A coat: grey wool, 0.5 m long.'), 'A coat: grey wool, 0.5 m long.')
        for tail in ('Refs: s01e005#001/57.', 'No variants are established. No conflicts are present. Refs: s01e013#001/9.',
                     'It has NO variants. There are no conflicting references.'):
            self.assertEqual(_said(_undumped('Purse', f'A purse 0.5 m wide, no clasp. {tail}')), 'A purse 0.5 m wide, no clasp.')
        self.assertEqual(_said('A purse of black leather; no variants are established. It has a strap.'),
                         'A purse of black leather. It has a strap.')
        self.assertFalse(_well_formed({'visual_desc': self.DUMP}))  # a batch entry like it is described alone

    def test_another_persons_trait_is_cut_from_a_look(self):
        lin = {'type': 'Character', 'ref_name': 'Lin', 'chapters': ['c1'], 'visual_desc': 'Plump man in a uniform.',
               'refs': [{'fact': 'wearing uniform one size too big'}, {'fact': 'wearing boots one size too small'}]}
        chen = {'type': 'Character', 'ref_name': 'Chen', 'chapters': ['c1'], 'refs': [{'fact': 'twenty-six years old'}],
                'visual_desc': 'Twenty-six-year-old robotics engineer wearing a uniform that is one size too big, '
                               'with boots one size too small, carrying a paper checklist and pencil.'}
        far = {**chen, 'ref_name': 'Far', 'chapters': ['c9']}  # shares no chapter with Lin: nothing to copy from
        entities = {'lin': lin, 'chen': chen, 'far': far}
        _drop_bleed(entities)
        self.assertEqual(chen['visual_desc'], 'Twenty-six-year-old robotics engineer, carrying a paper checklist and pencil.')
        self.assertEqual(lin['visual_desc'], 'Plump man in a uniform.')
        self.assertIn('one size too big', far['visual_desc'])

    def test_a_cut_leaves_no_headless_sentence(self):
        def cut(desc):
            janet = {'type': 'Character', 'ref_name': 'Janet', 'chapters': ['c1'], 'visual_desc': desc,
                     'refs': [{'fact': 'a scar down his left cheek'}]}
            other = {'type': 'Character', 'ref_name': 'Stanton', 'chapters': ['c1'], 'visual_desc': '',
                     'refs': [{'fact': 'a chunky rectangular body of brushed steel'}]}
            _drop_bleed({'janet': janet, 'stanton': other})
            return janet['visual_desc']
        lighter = ' She carries a lighter — a chunky rectangular body of brushed steel, two inches wide, with a .38 bore.'
        self.assertEqual(cut(f'A plain dress, no jewellery.{lighter} Sad eyes near a .38 pistol.'),
                         'A plain dress, no jewellery. Sad eyes near a .38 pistol.')
        self.assertEqual(cut(f'A plain dress.{lighter}'), 'A plain dress.')
        horse = 'Chunky rectangular body of brushed steel, saddled with stirrups.'
        self.assertEqual(cut(horse), horse)
        self.assertEqual(cut(f'In a {horse}'), f'In a {horse}')
        self.assertEqual(cut(f'A plump man. In a {horse} He smiles.'), 'A plump man. He smiles.')
        self.assertIn('a scar down his left cheek', cut('A man. He is a chunky rectangular body of brushed steel, a scar down his left cheek.'))
        self.assertEqual(cut('A man. It is a chunky rectangular body of brushed steel, by W.W. Beauchamp of Kansas. Grey eyes.'),
                         'A man. Grey eyes.')
