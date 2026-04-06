"""Blocking below frame props behavior."""
import unittest
from lib.animation.prompt_builder import without_unseen
from lib.studio.geometry.blocking.blocking import below_frame_props, concealed_props
from lib.studio.geometry.blocking.prompt_block import blocking_block
from lib.studio.geometry.blocking.room_blocking import panel_blocking
from lib.studio.screenwriter.enforce import canonical_panel_refs


class BelowFramePropTests(unittest.TestCase):
    def _panel(self, scale='CU', focus='Evelin', position="in The-Man's right hand on his knee at [leather-sofa]"):
        return {'drama_requirements': {'shot_scale': scale, 'focus_priority': {'primary_target': 'The-Man',
                                                                               'secondary_target': focus}},
                'references': ['The-Man', 'Folding-Knife'],
                'state': {'actors': [{'name': 'The-Man', 'in_frame': True, 'visual_ref': 'The-Man'}],
                          'props': [{'name': 'Folding-Knife', 'position': position}]}}

    def test_a_close_shot_drops_a_prop_resting_low_that_it_is_not_about(self):
        """S2P2/P4: the knife went from his knee to his throat."""
        self.assertEqual(below_frame_props(self._panel()), ['Folding-Knife'])
        self.assertEqual(below_frame_props(self._panel(focus='Folding-Knife')), [])
        self.assertEqual(below_frame_props(self._panel(scale='MS')), [])
        self.assertEqual(below_frame_props(self._panel(position="at his throat, two scraps on the parquet")), [])

    def test_nor_one_a_hand_holds_low_unless_the_action_is_with_it(self):
        held = self._panel(position="in The-Man's right hand at [leather-sofa]")
        self.assertEqual(below_frame_props(held), [])
        held['state']['props'][0]['hold'] = 'low'
        self.assertEqual(below_frame_props(held), ['Folding-Knife'])
        self.assertEqual(below_frame_props({**held, 'motion_action': 'The-Man raises the Folding-Knife'}), [])

    def test_canonical_refs_leave_it_out(self):
        merged = {'panels': [self._panel()]}
        canonical_panel_refs(merged, {'The-Man': {}, 'Folding-Knife': {}})
        self.assertEqual(merged['panels'][0]['references'], ['The-Man'])


class ConcealedPropTests(unittest.TestCase):
    """Dopusk S2P2, P8, P9: the motorcycle 'resting hidden in the reeds' came with its card and 'in frame: draw it'."""
    ANCHORS = {'room_m': [30, 30], 'zones': [{'id': 'yard', 'x': 0.5, 'y': 0.5}, {'id': 'reeds', 'x': 0.45, 'y': 0.4}], 'objects': []}

    def panel(self, position='resting hidden in [reeds] behind the men', change='unchanged — resting hidden', state='resting', target='Bob'):
        return {'panel_index': 1, 'scale': 'WS', 'location_references': ['Yard-View-Primary'], 'references': ['Bob', 'Suzuki'],
                'visual_start': 'Bob: standing\nPROP: Suzuki at reeds, resting in reeds\nCONTEXT: night', 'visual_end': 'PROP: Suzuki at reeds',
                'drama_requirements': {'shot_scale': 'WS', 'focus_priority': {'primary_target': 'Bob', 'secondary_target': target}},
                'state': {'actors': [{'name': 'Bob', 'visual_ref': 'Bob', 'in_frame': True, 'pose': 'standing',
                                      'placement': {'anchor': 'yard', 'relation': 'at', 'posture': 'standing'}}],
                          'props': [{'name': 'Suzuki', 'position': position, 'prop_change': change, 'state': state}]}}

    def block(self, panel):
        refs = {'Bob': {'type': 'Character'}, 'Suzuki': {'type': 'Object'},
                **{f'Yard-{v}': {'type': 'Outdoor', 'anchor_points': self.ANCHORS} for v in ('View-Primary', 'View-Opposite')}}
        return blocking_block(panel_blocking(panel, None, refs.get, '16:9'))

    def test_a_thing_hidden_in_something_is_neither_drawn_nor_referenced_nor_told_of(self):
        panel = self.panel()
        self.assertNotIn('Suzuki', self.block(panel))
        shown = without_unseen(panel)
        self.assertEqual((shown['visual_start'], shown['visual_end']), ('Bob: standing\nCONTEXT: night', ''))
        canonical_panel_refs({'panels': [panel]}, {'Bob': {}, 'Suzuki': {}})
        self.assertEqual(panel['references'], ['Bob'])

    def test_one_in_plain_sight_is(self):
        panel = self.panel(position='resting in [reeds]')
        self.assertIn('Suzuki: lies at [reeds]', self.block(panel))
        self.assertIs(without_unseen(panel), panel)

    def test_a_focus_a_thing_brought_out_held_or_behind_something_is_not_concealed(self):
        for said in ({'target': 'Suzuki'}, {'change': 'roars out of the reeds'}, {'state': 'held'}, {'state': 'moving'},
                     {'position': 'hidden behind [reeds]'}, {'position': 'on the table, base hidden in her palm'}):
            self.assertEqual(concealed_props(self.panel(**said)), [], said)
