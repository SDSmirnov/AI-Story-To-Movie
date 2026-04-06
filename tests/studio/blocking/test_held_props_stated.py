"""A prop the state puts in a hand is in that hand, whatever part of the body its position names."""
import unittest

from lib.studio.geometry.blocking.panel_props import held_props, in_hands
from lib.studio.geometry.positions.prop_holders import prop_holder, worn_by
from lib.studio.geometry.render3d.held import in_hand


def panel(position, state='held', hold='low', hand='', actors=('Gerakl', 'Stsilla'), **pose):
    return {'state': {'actors': [{'name': n, 'pose': pose.get(n, '')} for n in actors],
                      'props': [{'name': 'Club', 'position': position, 'state': state, 'hold': hold, 'hand': hand}]}}


class StatedHoldTests(unittest.TestCase):
    def held(self, *args, **kw):
        return [c.holder for c, _ in in_hands(panel(*args, **kw), {})]

    def test_a_club_held_low_at_the_hip_is_in_the_hand(self):
        """Oldie: 'Club at Gerakl's right hip', state held, reached neither the sketch nor the prompt in 27 of 33 panels."""
        self.assertEqual(self.held("at Gerakl's right hip on the Boat deck"), ['Gerakl'])
        self.assertEqual(self.held("at Gerakl's chest", hold='chest'), ['Gerakl'])
        self.assertIsNone(worn_by(panel("at Gerakl's chest", hold='chest')['state'], 'Club'))

    def test_what_no_hand_is_stated_to_have_stays_out(self):
        for state, hold in (('worn', ''), ('resting', ''), ('', ''), ('held', '')):
            self.assertEqual(self.held("at Gerakl's right hip", state=state, hold=hold), [], (state, hold))

    def test_it_is_not_in_the_hand_of_its_target_or_neighbour(self):
        for text in ("aimed at Stsilla's chest", "levelled toward Stsilla's head", "near Stsilla's side"):
            self.assertIsNone(prop_holder(panel(text)['state'], 'Club'), text)
        self.assertEqual(self.held("aimed at Stsilla's chest", hold='aimed', Gerakl='levels the Club'), ['Gerakl'])

    def test_the_hand_reaches_the_prompt_and_the_sketch(self):
        [(_, _, text)] = held_props(panel("at Gerakl's right hip", hand='right'), {})
        self.assertEqual(text, "at Gerakl's right hip, in their own right hand")
        [(_, _, text)] = held_props(panel("in Gerakl's left hand", hand='left'), {})
        self.assertEqual(text, "in Gerakl's left hand")
        self.assertTrue(in_hand('Club', 'at the hip', hand='left').left)
        self.assertFalse(in_hand('Club', 'his left hand free', hand='right').left)
        self.assertTrue(in_hand('Club', 'in his left hand').left)
