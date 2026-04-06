"""Panel lint visual behavior."""
import unittest
from lib.studio.qa.panel_lint import contact_notes, visual_issues


class Pass2FrameLintTests(unittest.TestCase):
    P2 = {'panels': [{'panel_index': 3, 'visual_start': 'CU 50mm\nBride: frame-center FG, SIDE→gaze:Man,chest->Man,'
                                                        'head->Man, standing\nBG: far wall'}]}

    def test_an_actor_line_for_someone_the_blocking_does_not_draw_fails(self):
        issues = visual_issues(self.P2, None, 1, {3: ('Man', {'Bride', 'Evelin'})})
        texts = [i.message for i in issues]
        self.assertTrue(any('Bride' == i.character and 'does not frame them' in i.message for i in issues), texts)
        self.assertTrue(any('no ACTOR line for Man' in t for t in texts), texts)

    def test_a_variation_name_counts_as_the_subject_line(self):
        p2 = {'panels': [{'panel_index': 1, 'visual_start': 'Evelin-Exposed-Corset: standing, gaze:mirror-zone'}]}
        self.assertEqual(visual_issues(p2, None, 1, {1: ('Evelin', set())}), [])

    def test_a_stand_in_line_left_in_the_text_fails(self):
        """Billionaire S3P9: 'Distracting placeholder to be replaced below.' reached the render prompt."""
        lint = lambda text: visual_issues({'panels': [{'panel_index': 9, 'visual_start': text}]}, None, 3)
        self.assertIn('placeholder', lint('Distracting placeholder to be replaced below.\nAlisa: standing')[0].message)
        self.assertEqual(lint('Alisa: standing\nPROP: a placeholder card on the table'), [])

    def test_without_frames_only_pass_1a_flags_count(self):
        self.assertEqual(visual_issues(self.P2, None, 1), [])


class EndFrameTests(unittest.TestCase):
    @staticmethod
    def noted(action, end):
        p1a = {'panels': [{'panel_index': 2, 'state': {'actors': [{'name': 'Ninja', 'motion_action': action}]}}]}
        return [i.character for i in contact_notes({'panels': [{'panel_index': 2, 'visual_end': f'BG: field\n{end}'}]}, p1a, 6)]

    def test_an_end_frame_short_of_its_contact_is_noted(self):
        """Oldie S6P2, S10P4: the clip performed the miss."""
        self.assertEqual(self.noted("descends onward onto Joshua's thumbs", 'Ninja: airborne, fingertips 4 cm from thumb tips not yet touching'), ['Ninja'])
        self.assertEqual(self.noted('pushes him through the doorway', 'Ninja: left hand 5 cm from Bob back not yet contacting it'), ['Ninja'])

    def test_a_reach_a_made_contact_and_another_actors_line_are_not(self):
        self.assertEqual(self.noted('reaches toward the terminals', 'Ninja: hand 3 cm from the terminals, not yet touching'), [])
        self.assertEqual(self.noted('grabs the bar', 'Ninja: fingers closed on the bar'), [])
        self.assertEqual(self.noted('grabs the bar', 'Ninja: holds the bar\nBob: hand not yet touching the desk'), [])

    @staticmethod
    def fallen(intent, end):
        p2 = {'panels': [{'panel_index': 6, 'visual_start': 'Joshua: lying, gaze:Brute\nBrute: standing', 'visual_end': end}]}
        return [i for i in visual_issues(p2, None, 3, p1={'panels': [{'panel_index': 6, 'motion_intent': intent}]}) if 'already falling' in i.message]

    def test_a_shot_does_not_end_in_the_fall_the_next_panel_performs(self):
        """Oldie S3P6."""
        shot = 'Joshua turns and fires the Magnum twice at Brute'
        self.assertEqual(len(self.fallen(shot, 'Brute: standing, spine arching backward mid-fall')), 1)
        self.assertEqual(self.fallen(shot, 'Brute: standing, chest thrown back, weight on heels\nPROP: brass casing falling'), [])
        self.assertEqual(len(self.fallen(shot, 'BG: shore\nBrute: lying, flat on his back')), 1)
        self.assertEqual(self.fallen(shot, 'Joshua: lying, arm out\nBrute: standing'), [])  # down before the shot
        self.assertEqual(self.fallen('Brute trips on the root', 'Brute: mid-fall over the root'), [])
        for told in ('Joshua fires and Brute falls', 'A rifle shot cracks; Brute is thrown clear'):  # Pass 1's to split
            self.assertEqual(self.fallen(told, 'Brute: lying, mid-fall'), [])
