"""Blocking part shot behavior."""
import unittest
from lib.studio.geometry.blocking.blocking import part_shot


class HandsInsertTests(unittest.TestCase):
    @staticmethod
    def _panel(primary: str, secondary: str) -> dict:
        return {'scale': 'ECU', 'drama_requirements': {'shot_scale': 'ECU', 'focus_priority': {
            'primary_target': primary, 'secondary_target': secondary}}}

    def test_another_persons_face_at_the_edge_keeps_a_hands_insert(self):
        """S2P6: 'Stanton-Frelaine's eye above the gun sight' made Janet's hands on the lighter a face from below."""
        self.assertEqual(part_shot(self._panel("Janet-Marie Patzig's hands on the cigarette lighter",
                                               "Stanton-Frelaine's eye above the gun sight in the foreground")), 'HANDS')

    def test_the_same_persons_face_is_a_face_shot(self):
        self.assertIsNone(part_shot(self._panel("Martin's hands on the sheet", "Martin's eyes")))

    def test_a_shot_held_on_a_fist_and_the_face_is_a_face_shot(self):
        """Oldie: 'Hold on Gerakl's raised fist and face' cut the head off his line."""
        held = lambda what: {**(p := self._panel('Gerakl', 'dog heads')), 'drama_requirements': {
            **p['drama_requirements'], 'movement_intent': {'target_trajectory': f"Hold on Gerakl's raised {what}"}}}
        self.assertEqual([part_shot(held('fist')), part_shot(held('fist and face'))], ['HANDS', None])

    def test_an_owner_named_without_a_possessive(self):
        """Sevens.07 S5P4: 'Cigarette-Lighter-Weapon-Aimed in Janet-Marie-Patzig hand' over his face was a face shot."""
        cast = {'state': {'actors': [{'name': 'Janet-Marie-Patzig'}, {'name': 'Stanton-Frelaine'}]}}
        lighter = 'Cigarette-Lighter-Weapon-Aimed in Janet-Marie-Patzig hand'
        self.assertEqual(part_shot({**self._panel(lighter, 'Stanton-Frelaine face'), **cast}), 'HANDS')
        self.assertIsNone(part_shot({**self._panel(lighter, "Janet's face"), **cast}))

    def test_two_who_share_a_word_of_their_names_are_two(self):
        for one, other in (('Tall-Man', 'Bearded-Man'), ('Ruslan-Petrov', 'Alisa-Petrov')):
            cast = {'state': {'actors': [{'name': other}, {'name': one}]}}
            self.assertEqual(part_shot({**self._panel(f"{one}'s hand", f'{other} face'), **cast}), 'HANDS')
