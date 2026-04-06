"""Positions resting props behavior."""
import unittest
from lib.studio.geometry.positions.prop_holders import prop_holder
from lib.studio.geometry.blocking.panel_props import prop_claim, resting_props


ANCHORS = {'objects': [{'id': 'exit-door', 'x': 0.5, 'y': 0.0, 'width_x': 0.15, 'depth_y': 0.02},
                       {'id': 'right-wall-steel-column', 'x': 0.97, 'y': 0.5, 'width_x': 0.03, 'depth_y': 0.03},
                       {'id': 'full-length-mirror', 'x': 0.05, 'y': 0.3, 'width_x': 0.02, 'depth_y': 0.1}],
           'zones': [{'id': 'fallen-green-dress-zone', 'x': 0.5, 'y': 0.5}]}


class WornPropTests(unittest.TestCase):
    STATE = {'actors': [{'name': 'The-Man'}, {'name': 'Evelin'}],
             'props': [{'name': 'Wristwatch', 'position': "on The-Man's left wrist at [fallen-green-dress-zone]"},
                       {'name': 'Hairpins', 'position': "set in Evelin's pinned updo at [fallen-green-dress-zone]"},
                       {'name': 'Knife', 'position': "blade beside Evelin's shoulder"},
                       {'name': 'Vase', 'position': 'standing upright at [fallen-green-dress-zone]'},
                       {'name': 'green-dress', 'position': 'heaped in folds on [carpet] at [fallen-green-dress-zone]'}]}

    def test_a_worn_prop_has_a_wearer(self):
        self.assertEqual(prop_holder(self.STATE, 'Wristwatch'), 'The-Man')
        self.assertEqual(prop_holder(self.STATE, 'Hairpins'), 'Evelin')
        self.assertIsNone(prop_holder(self.STATE, 'Knife'))

    def test_the_named_person_holds_it(self):
        names = ('Saber-Duelist', 'Foil-Duelist', 'Boz', 'Harry', 'Thompson-Gang', 'Max')
        for position, holder in (("held in Foil-Duelist's right hand", 'Foil-Duelist'),
                                 ('held in the right hand of the Thompson-Gang man', 'Thompson-Gang'),
                                 ("on Harry's raised left wrist", 'Harry'), ("holstered on Harry's right hip", 'Harry'),
                                 ("in Harry's extended right hand beside Boz", 'Harry'),
                                 ('held muzzle-down by Max', 'Max'), ("held lit between Max's left fingers", 'Max'),
                                 ("clamped between Max's hands", 'Max'), ("on [table], between Max's lowered hands", None),
                                 ("clipped to Max's left shoulder strap", 'Max'), ("held low at Max's hip", 'Max'),
                                 ("fastened on Max's left cuff", 'Max'), ('held aimed by Max', 'Max'),
                                 ("held raised in front of Max's chest", 'Max'), ("wedged behind Max's right ear", 'Max'),
                                 ("in the fling-out pocket on the front of Max's grey jacket", 'Max'),
                                 ("in Max's hands, held flat against Thompson-Gang's chest", 'Max'),
                                 ("one in Harry's hand, one in Boz's hand", 'Harry'),
                                 ("held pointing at Max's chest", None), ("on its side, lying across Max's right thigh", None),
                                 ("passed from Boz's left hand to Harry's hands", 'Harry'),
                                 ("held in Saber Duelist's right hand", 'Saber-Duelist'), ("near Max's left hand", None),
                                 ("clear of Max's hands", None), ('', None), (None, None)):
            with self.subTest(position=position):
                state = {'actors': [{'name': n} for n in names], 'props': [{'name': 'Thing', 'position': position}]}
                self.assertEqual(prop_holder(state, 'Thing'), holder)

    def test_a_holder_off_the_panel_is_a_name_not_a_word(self):
        for position, holder in (("in Ned-Logan's left hand at [rock]", 'Ned-Logan'),
                                 ("in Ned Logan's coat pocket", 'Ned Logan'),
                                 ('held in the right hand of Ned-Logan', 'Ned-Logan'),
                                 ('held in the right hand of a stranger', None), ('worn on strap around the neck', None)):
            with self.subTest(position=position):
                state = {'actors': [{'name': 'Max'}], 'props': [{'name': 'Thing', 'position': position}]}
                self.assertEqual(prop_claim(state, 'Thing').holder, holder)

    def test_an_anchor_id_is_no_resting_verb(self):
        """'[fallen-green-dress-zone]' put the watch and the hairpins on the floor with 'draw it'."""
        self.assertEqual(resting_props(self.STATE, ANCHORS), (('green-dress', 'fallen-green-dress-zone'),))
