"""What a cut may not change on a body: the hand a prop is in, a part its look hides."""
import unittest

from lib.studio.qa.panel_lint import hidden_part_issues, switched_hand_issues


class SwitchedHandTests(unittest.TestCase):
    def found(self, *hands, action='turns his head', cut=False):
        return [i.panel_index for i in switched_hand_issues({'panels': [
            {'panel_index': i, 'state': {'time_cut': cut, 'actors': [{'name': 'Gerakl', 'motion_action': action}], 'props': [
                {'name': 'Club', 'position': "in Gerakl's hand", 'state': 'held', 'hold': 'low', 'hand': h}]}}
            for i, h in enumerate(hands, 1)]}, 1)]

    def test_a_club_that_jumps_hands_across_a_cut_is_sent_back(self):
        self.assertEqual(self.found('right', 'left', 'left'), [2])

    def test_a_kept_hand_a_stated_switch_or_a_time_cut_passes(self):
        self.assertEqual(self.found('right', 'right'), [])
        self.assertEqual(self.found('right', 'left', action='passes the Club to his other hand'), [])
        self.assertEqual(self.found('right', 'left', cut=True), [])


class HiddenPartTests(unittest.TestCase):
    REFS = {'Stsilla': {'visual_desc': 'A woman with curly hair', 'variations': ['Stsilla-Dog-Heads-Only']},
            'Stsilla-Dog-Heads-Only': {'character_ref': 'Stsilla', 'visual_desc':
                                       "Only six dog heads, with no woman's head, no torso, no dog bodies, and no tail shown."}}

    def found(self, action, look='Stsilla-Dog-Heads-Only', refs=None):
        state = {'actors': [{'name': 'Stsilla', 'visual_ref': look, 'motion_action': action}]}
        return [i.message for i in hidden_part_issues({'panels': [{'panel_index': 5, 'state': state}]}, 2, refs or self.REFS)]

    def test_a_head_its_look_hides_needs_the_look_that_has_it(self):
        """Oldie S2P5: she put her head out of the cave on the card of the dogs alone."""
        [message] = self.found('pushes her curly head out of the cave mouth')
        self.assertIn("'into <variation>' (Stsilla)", message)

    def test_a_named_look_or_what_the_card_shows_passes(self):
        self.assertEqual(self.found('pushes her curly head out of the cave mouth, into Stsilla'), [])
        self.assertEqual(self.found('turns the six dog heads toward Gerakl'), [])
        self.assertEqual(self.found('lowers her head', look='Stsilla'), [])

    def test_no_head_covering_hides_no_head(self):
        self.assertEqual(self.found('lowers her head', look='Stsilla', refs={'Stsilla': {'visual_desc': 'no head covering, no hair ornament'}}), [])
