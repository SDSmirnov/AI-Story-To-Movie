"""Panel lint motion behavior."""
import os
import unittest
from unittest import mock
from lib.core.prompts import LINE_PAUSE, VOICE_CHARS_PER_SEC
from lib.studio.qa import panel_lint


ACTORS = ('General-Director', 'Manager', 'Chief-Accountant')


def _panel(in_frame: tuple, **fields) -> dict:
    return {'state': {'actors': [{'name': n, 'in_frame': n in in_frame, 'pose': 'seated'} for n in ACTORS]}, **fields}


P7 = _panel(('General-Director',),
            motion_prompt="0s→1.9s: General-Director head pivots 15° toward Manager, gaze locking onto Manager. "
                          "OFF-FRAME: Manager and Chief-Accountant are off-frame.",
            visual_end="ECU 70mm low-angle cam@conference-table\nGeneral-Director: seated, gaze:Manager")


P6_DIALOGUE = ("Гендир (м): Именно. Всё это допускалось только потому, что актёры продвигали идеи и товары. "
               "Менеджер (м): А сейчас в этом нет необходимости!")


def _p1a(*panels: dict) -> dict:
    return {'panels': [{'panel_index': i, **p} for i, p in enumerate(panels, 1)]}



class PlannedCryTests(unittest.TestCase):
    PLAN = {'scene_instructions': 'P1 [scene_open | WS | Canyon]:\n  ACTION: His legs slide out of sight; a low groan rises.\n  '
                                  'EMOTION: dust\n  DIALOGUE SEED: — silence —'}

    def found(self, **p3):
        return [i.message for i in panel_lint.sound_issues({'panels': [{'panel_index': 1, **p3}]}, self.PLAN, 1)]

    def test_a_planned_groan_nothing_sounds_is_sent_back(self):
        [message] = self.found(sound_design='harsh wind, boots scraping dust')
        self.assertIn('groan', message)
        for sound in ('wind, a low groan from behind the rock', 'a faint moaning below'):
            self.assertEqual(self.found(sound_design=sound), [], sound)

    def test_sobering_up_is_no_sob(self):
        plan = {'scene_instructions': self.PLAN['scene_instructions'].replace('a low groan rises', 'he sobers')}
        self.assertEqual(panel_lint.sound_issues({'panels': [{'panel_index': 1, 'sound_design': 'wind'}]}, plan, 1), [])

    def test_a_scream_with_words_is_the_line(self):
        plan = {'scene_instructions': self.PLAN['scene_instructions'].replace('a low groan rises', 'he screams')}
        for line, count in (('Slim (m): Oh, Jesus!', 0), ('', 1)):
            p3 = {'panels': [{'panel_index': 1, 'sound_design': 'wind', 'dialogue': line}]}
            self.assertEqual(len(panel_lint.sound_issues(p3, plan, 1)), count)


class LintTests(unittest.TestCase):
    def _issues(self, **panel):
        p3 = {'panels': [{'panel_index': 1, 'duration': 4, **panel}]}
        with mock.patch.dict(os.environ, {'AI_VIDEO_MODEL': 'alibaba/wan-3.0'}):
            return [i.message for i in panel_lint.motion_issues(p3, 1, _p1a(P7))]

    def test_an_off_screen_voice_passes_and_a_pivot_line_fails(self):
        self.assertEqual(self._issues(dialogue='Менеджер (м): Эврика!'), [])
        self.assertEqual(len(self._issues(dialogue='Гендир (м): Эврика!', hook_type='pivot')), 1)
        self.assertEqual(self._issues(voiceover='Артисты отправляются на свалку.', hook_type='pivot'), [])

    def test_two_speakers_on_a_line_and_a_long_line_fail(self):
        messages = self._issues(dialogue=P6_DIALOGUE.replace('Менеджер', 'Гендир'), duration=10)
        self.assertTrue(any('own line' in m for m in messages), messages)
        self.assertTrue(any('over 8' in m for m in messages), messages)

    def test_the_budget_is_the_clip_the_model_makes(self):
        """S1P6: 20 s asked, 15 s made on wan-3.0: the 39-word monologue was squeezed into it."""
        messages = self._issues(dialogue='Гендир (м): ' + 'Слово ' * 19 + '\n' + 'Гендир (м): ' + 'Длиннющее ' * 7
                                + ('\nГендир (м): ' + 'Предложение ' * 6) * 2, duration=20)
        self.assertTrue(any('over the 15s clip' in m for m in messages), messages)
        self.assertTrue(any(f'{round(VOICE_CHARS_PER_SEC * (15 - 3 * LINE_PAUSE))}-char budget of a 15s clip with 3 pause(s)' in m for m in messages), messages)

    def test_a_hook_over_its_cap_fails_in_pass_1_too(self):
        p1 = {'panels': [{'panel_index': 1, 'hook_type': 'cold_open/revelation', 'duration': 7},
                         {'panel_index': 2, 'hook_type': 'escalation', 'duration': 7}]}
        [issue] = panel_lint.architecture_issues(p1, 1)
        self.assertEqual(issue.panel_index, 1)
        self.assertIn('cold_open panel runs 7s, over its 4s cap', issue.message)
