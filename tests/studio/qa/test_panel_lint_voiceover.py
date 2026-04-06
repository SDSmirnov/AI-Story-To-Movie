"""Panel lint voiceover behavior."""
import unittest
from lib.studio.qa import panel_lint


SOURCE = '\n\n'.join([
    '“Drive around the block very slowly,” he told the driver.',
    '“But why don’t you hire some spotters?” he asked.',
    '“Now I can join the Tens,” he heard her say elatedly as she squeezed the trigger.',
    'It’s too easy, he told himself. She must have known all along.',
])


class PassThreeVoiceoverTests(unittest.TestCase):
    def test_a_panels_voiceover_is_checked_against_the_source_and_the_scene(self):
        p3 = {'panels': [{'panel_index': 3, 'voiceover': 'This is too easy.'},
                         {'panel_index': 4, 'voiceover': 'Too easy for sport.'},
                         {'panel_index': 5, 'voiceover': 'The hammer falls now.'},
                         {'panel_index': 6, 'voiceover': ''}]}
        self.assertEqual([i.panel_index for i in panel_lint.voiceover_issues(p3, 1, SOURCE)], [4, 5])
        self.assertEqual([i.panel_index for i in panel_lint.voiceover_issues(p3, 1, '')], [4])  # no source: repeats only


class UnplannedVoiceTests(unittest.TestCase):
    PLAN = {'scene_instructions': 'P1 [scene_open | MS | Shore]:\nACTION: Джошуа видит мотоцикл в камышах.\n'
                                  'P2 [reaction | CU | Shore]:\nACTION: Он бежит.\nDIALOGUE SEED: Джошуа (VO): “Лишь бы завёлся.”\n'
                                  'P3 [action | MS | Shore]:\nACTION: Выстрел.\nP4 [action | MS | Shore]:\nACTION: Тишина.'}

    def noted(self, *lines, plan=PLAN):
        p3 = {'panels': [{'panel_index': i, 'voiceover': line} for i, line in enumerate(lines, 1)]}
        return [i.panel_index for i in panel_lint.unplanned_voice_notes(p3, plan, 3)]

    def test_a_voiceover_the_plan_has_nowhere_near_is_noted(self):
        self.assertEqual(self.noted('', '', 'Теперь он видит магнум.', 'Лишь бы завёлся.'), [3, 4])  # both are planned two panels away
        self.assertEqual(self.noted('', 'Сияние из высших реальностей.', '', ''), [2])

    def test_a_planned_line_moved_by_one_a_silent_panel_and_a_plan_without_blocks_are_not(self):
        self.assertEqual(self.noted('Лишь бы завёлся.', '', 'Лишь бы завёлся!', ''), [])
        self.assertEqual(self.noted('Сияние.', '', '', '', plan={'scene_instructions': 'Он бежит.'}), [])
