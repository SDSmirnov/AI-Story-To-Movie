"""prompts.LISTENER: whoever moves the mouth while a line is heard is given that line by the video model."""
import unittest

from lib.studio.qa.panel_lint import listener_issues

PERSON = {'Геракл': 'Gerakl', 'Сцилла': 'Stsilla'}.get


class ListenerTests(unittest.TestCase):
    def found(self, motion, dialogue, duration=10):
        p3 = {'panels': [{'panel_index': 8, 'duration': duration, 'motion_prompt': motion, 'dialogue': dialogue}]}
        return [(i.character, i.message) for i in listener_issues(p3, 2, {'Gerakl', 'Stsilla'}, PERSON)]

    SAID = 'Геракл (m): Нижняя?!\nСцилла (f, off-screen): Нижняя. Я чудовище, если ты не знал.\nГеракл (m): Знаю.'

    def test_a_mouth_opened_over_anothers_line_is_sent_back(self):
        """Oldie S2P8: his mouth opened at 3-6 s, while Scylla spoke."""
        [(who, message)] = self.found('0s→1s: Gerakl head tilts. 4s→6s: Gerakl mouth opens 2 cm toward Stsilla.', self.SAID)
        self.assertEqual(who, 'Gerakl')
        self.assertIn("Stsilla's line is heard", message)

    def test_his_own_line_may_move_his_mouth(self):
        self.assertEqual(self.found('1s→2.5s: Gerakl mouth opens. 4s→6s: Gerakl chest rises.', self.SAID), [])

    def test_a_nod_counts_only_to_a_voice_with_no_face(self):
        motion = '4s→6s: Gerakl nods once.'
        self.assertEqual(len(self.found(motion, self.SAID)), 1)
        self.assertEqual(self.found(motion, self.SAID.replace(', off-screen', '')), [])

    def test_an_untimed_mouth_counts_only_without_a_line(self):
        self.assertEqual(self.found('Gerakl opens his mouth.', self.SAID), [])
        self.assertEqual(len(self.found('Gerakl opens his mouth.', 'Сцилла (f): Я чудовище.')), 1)

    def test_a_silent_panel_has_no_listener(self):
        self.assertEqual(self.found('0s→3s: Gerakl jaw drops.', ''), [])
