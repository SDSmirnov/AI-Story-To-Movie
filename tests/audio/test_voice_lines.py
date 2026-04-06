"""voice-lines: the screenplay's lines, their marks and their recordings."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from lib.animation.voice_track import recording
from lib.audio import voice_markup
from lib.audio.voice_lines import NARRATOR, load_voices, script_lines, spoken_text, with_edits
from lib.audio.voice_takes import Takes, misread
from lib.commands import audio

REFS = {'Gerakl': {'name': 'Gerakl', 'type': 'Character', 'story_name': 'Геракл'}}
SCENES = [{'scene_id': 2, 'panels': [
    {'panel_index': 3, 'dialogue': 'Gerakl (m): «Я бешеный.»\nGerakl (m): (laughs)\nVoice (f, off-screen): “А то что?”'},
    {'panel_index': 4, 'dialogue': '', 'voiceover': 'Убил.', 'voiceover_settings': {'actor': 'Narrator'}},
    {'panel_index': 5, 'dialogue': '', 'voiceover': 'Я устал.', 'voiceover_settings': {'actor': 'Gerakl'}}]}]
ACUTE = '\u0301'


class LineTests(unittest.TestCase):
    def test_every_line_has_its_place_and_speaker(self):
        self.assertEqual([tuple(line.values()) for line in script_lines(SCENES, REFS)], [
            ('02_003_1', 'Gerakl', 'Я бешеный.'), ('02_003_2', 'Voice', 'А то что?'),
            ('02_004_vo', NARRATOR, 'Убил.'), ('02_005_vo', 'Gerakl', 'Я устал.')])

    def test_edits_stay_with_their_words_when_a_line_is_put_before_them(self):
        kept = [{'id': '02_003_1', 'speaker': 'Gerakl', 'source': 'Ну.', 'tone': 'зло', 'text': 'Ну.'},
                {'id': '02_009_1', 'speaker': 'Gerakl', 'source': 'Ну.', 'tone': 'тихо', 'text': 'Ну!'}]
        fresh = [{'id': i, 'speaker': 'Gerakl', 'source': s} for i, s in
                 (('02_001_1', 'Ну.'), ('02_003_1', 'Кто?'), ('02_003_2', 'Ну.'))]
        self.assertEqual([(x['tone'], x['text']) for x in with_edits(fresh, kept)], [('тихо', 'Ну!'), ('', ''), ('зло', 'Ну.')])

    def test_the_list_s_stress_wins_and_keeps_the_capital(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'list.json'
            path.write_text(json.dumps({'voices': {'Gerakl': {'voice': 'bill'}, 'Рассказчик': 'daniel'},
                                        'stress': {'бешеный': f'бе{ACUTE}шеный'}}))
            voices = load_voices(path, REFS)
        self.assertEqual(voices.by_speaker, {'Gerakl': 'bill', NARRATOR: 'daniel'})
        self.assertEqual(spoken_text({'text': f'Беше{ACUTE}ный бык.'}, voices.stress), f'Бе{ACUTE}шеный бык.')


class MarkTests(unittest.TestCase):
    def test_what_is_refused(self):
        good = f'Я бе{ACUTE}шеный, ёжик.'
        self.assertEqual(voice_markup.issue('Я бешеный, ежик.', good), '')
        for bad in ('Я бешеный, ёжик.', f'Я бе{ACUTE}ше{ACUTE}ный, ёжик.', f'Я злой, ёжик{ACUTE}.', f'Я беш{ACUTE}еный, ёжик.'):
            self.assertTrue(voice_markup.issue('Я бешеный, ежик.', bad), bad)
        self.assertEqual(voice_markup.issue('Who are you?', 'Who are you?'), '')

    def test_one_stress_serves_a_compound_and_a_preposition_s_noun(self):
        for text in (f'Ого-го{ACUTE}!', f'Он утоми{ACUTE}л до{ACUTE} смерти.', f'Впрок не бо{ACUTE}льно-то.', f'Из-за коро{ACUTE}в.'):
            self.assertEqual(voice_markup.issue(text.replace(ACUTE, ''), text), '')

    def test_yo_is_asked_for_in_a_one_syllable_word_after_its_preposition(self):
        for source, bad, good in (('А в чем дело?', f'А в чем де{ACUTE}ло?', f'А в чём де{ACUTE}ло?'), ('Он на нем.', 'Он на нем.', 'Он на нём.')):
            self.assertIn('ё', voice_markup.issue(source, bad))
            self.assertEqual(voice_markup.issue(source, good), '')
        self.assertEqual(voice_markup.issue('Чем богаты. Не всем.', f'Чем бога{ACUTE}ты. Не всем.'), '')
        self.assertIn('ё', voice_markup.issue('В своем доме.', f'В свое{ACUTE}м до{ACUTE}ме.'))
        self.assertEqual(voice_markup.issue('Не о чем говорить.', f'Не{ACUTE} о чем говори{ACUTE}ть.'), '')
        self.assertIn('no stress', voice_markup.issue('Из-за коров.', f'И{ACUTE}з-за коро{ACUTE}в.'))

    def test_a_mark_on_yo_is_dropped(self):
        line = {'id': '1', 'speaker': 'Gerakl', 'source': 'Еще что?', 'tone': '', 'text': ''}
        voice_markup.mark_up(mock.Mock(**{'make_json.return_value': {'lines': [{'id': '1', 'tone': '', 'text': f'Ещё{ACUTE} что?'}]}}), {}, [line])
        self.assertEqual(line['text'], 'Ещё что?')

    def test_a_refused_line_is_asked_again_with_the_reason(self):
        line = {'id': '02_003_1', 'speaker': 'Gerakl', 'source': 'Я бешеный.', 'tone': '', 'text': ''}
        reply = lambda text: {'lines': [{'id': '02_003_1', 'tone': '[устало]', 'text': text}]}
        llm = mock.Mock(**{'make_json.side_effect': [reply('Я злой.'), reply(f'Я бе{ACUTE}шеный.')]})
        voice_markup.mark_up(llm, SCENES[0], [line])
        self.assertEqual((line['tone'], line['text']), ('устало', f'Я бе{ACUTE}шеный.'))
        self.assertIn('REJECTED LAST TIME', llm.make_json.call_args.args[0])

    def test_the_model_reads_the_tone_the_screenplay_gives_the_narrator(self):
        scene = {'panels': [{'panel_index': 4, 'voiceover': 'Убил.', 'voiceover_settings': {'tone': 'dry, tired'}}]}
        line = {'id': '02_004_vo', 'speaker': NARRATOR, 'source': 'Убил.', 'tone': '', 'text': ''}
        llm = mock.Mock(**{'make_json.return_value': {'lines': []}})
        voice_markup.mark_up(llm, scene, [line])
        self.assertIn('Voiceover (dry, tired): Убил.', llm.make_json.call_args.args[0])

    def test_a_line_never_marked_is_voiced_plain_and_told(self):
        line = {'id': '02_003_1', 'speaker': 'Gerakl', 'source': 'Я бешеный.', 'tone': '', 'text': ''}
        llm = mock.Mock(**{'make_json.return_value': {'lines': []}})
        voice_markup.mark_up(llm, SCENES[0], [line])
        self.assertEqual(line['text'], 'Я бешеный.')
        self.assertIn('no stress', voice_markup.issue(line['source'], line['text']))


class WordTests(unittest.TestCase):
    def test_doubled_extra_and_lost_words_are_bad_takes(self):
        for text, heard in (('Я. Чудовище.', 'Я. Я. Чудовище.'), ('Я чудовище.', 'Я чудовище. Я чудовище.'),
                            ('Ага. Ясно.', 'Ясно.'), ('Не буду.', 'Не знаю.')):
            self.assertTrue(misread(text, heard)[0], heard)

    def test_another_spelling_is_only_told(self):
        for text, heard in (('Везу Эврисфею.', 'Везу Эврисфее.'), ('Я головоногая.', 'Я голова ногая.'), ('Две. Две утонули.', '2. Две утонули.')):
            again, told = misread(text, heard)
            self.assertFalse(again, heard)
            self.assertTrue(told)
        self.assertEqual(misread(f'Э{ACUTE}то ещё что?', 'это еще что'), (False, ''))


class CommandTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.voiceover = self.root / 'voiceover'
        self.voiceover.mkdir()
        self.film(SCENES)
        self.voices(Gerakl='bill', Voice='lily', Narrator='daniel')
        self.calls, self.says = [], {}
        mark = lambda prompt, schema: {'lines': [
            {'id': line.split(' | ')[0], 'tone': 'сухо', 'text': self.marked(line.split(' | ')[2])}
            for line in prompt.split('LINES:\n')[1].splitlines()]}
        self.text = mock.Mock(**{'make_json.side_effect': mark})
        project = SimpleNamespace(output_dir=self.root, character_info=REFS, openrouter_api_key='k')
        for name, value in (('Project', lambda: project), ('load_named_refs', lambda p: None), ('_make_llm', lambda *a: self.text),
                            ('_hearing', lambda language: lambda f: f.read_text().split('|')[1]),
                            ('OpenRouterLLM', lambda **k: SimpleNamespace(make_speech=self.speak))):
            patch = mock.patch.object(audio, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    @staticmethod
    def marked(text):
        return text.replace('бешеный', f'бе{ACUTE}шеный').replace('Убил', f'Уби{ACUTE}л').replace('устал', f'уста{ACUTE}л')

    def film(self, scenes):
        (self.root / 'animation_metadata.json').write_text(json.dumps({'scenes': scenes}))

    def voices(self, **named):
        (self.voiceover / 'list.json').write_text(json.dumps({'voices': {k: {'voice': v} for k, v in named.items()}}))

    def speak(self, text, voice, out, tone):
        self.calls.append((voice, text))
        heard = self.says.get(text, [text]).pop(0) if self.says.get(text) else text
        out.write_text(f'{voice} take {len(self.calls)}|{heard}')
        return True

    def run_it(self, **args):
        audio.cmd_voice_lines(SimpleNamespace(**{'scene': 'all', 'panel': 'all', 'voices': '', 'dry_run': False, 'force': False,
                                                 'llm': 'openrouter', **args}))

    def line(self, i):
        return (self.voiceover / 'lines' / f'{i}.mp3').read_text()

    def test_the_cast_and_the_narrator_are_recorded_once(self):
        self.run_it()
        self.assertEqual(sorted(self.calls), [('bill', f'Я бе{ACUTE}шеный.'), ('bill', f'Я уста{ACUTE}л.'),
                                              ('daniel', f'Уби{ACUTE}л.'), ('lily', 'А то что?')])
        self.assertTrue(self.line('02_004_vo').startswith('daniel'))
        self.run_it()
        self.assertEqual((len(self.calls), self.text.make_json.call_count), (4, 1))

    def test_a_moved_line_keeps_its_take_and_a_changed_one_is_recorded(self):
        self.run_it()
        before = self.line('02_003_2')
        moved = [{'scene_id': 2, 'panels': [{'panel_index': 7, 'dialogue': 'Voice (f): А то что?'}, SCENES[0]['panels'][1]]}]
        self.film(moved)
        self.run_it()
        self.assertEqual((self.line('02_007_1'), len(self.calls)), (before, 4))
        self.assertEqual(sorted(f.stem for f in (self.voiceover / 'lines').iterdir()), ['02_004_vo', '02_007_1'])
        edited = json.loads((self.voiceover / 'lines.json').read_text())
        edited['lines'][0]['text'] = 'А то — что?'
        (self.voiceover / 'lines.json').write_text(json.dumps(edited))
        self.run_it()
        self.assertEqual(self.calls[4:], [('lily', 'А то — что?')])

    def test_a_doubled_line_is_said_again(self):
        self.says = {'А то что?': ['А то что? А то что?', 'А то что?']}
        self.run_it(panel='3')
        self.assertEqual(self.calls.count(('lily', 'А то что?')), 2)
        self.assertTrue(self.line('02_003_2').endswith('|А то что?'))
        self.assertFalse(list((self.voiceover / 'takes').glob('*.part.mp3')))

    def test_a_take_wrong_three_times_is_kept_and_not_paid_for_again(self):
        self.says = {'А то что?': ['А что?', 'А то?', 'А то то что?', 'А то что?']}
        self.run_it(panel='3')
        self.run_it(panel='3')
        self.assertEqual(self.calls.count(('lily', 'А то что?')), 3)

    def test_a_recording_put_there_by_hand_stays(self):
        (self.voiceover / 'lines').mkdir()
        (self.voiceover / 'lines' / '02_003_2S.mp3').write_text('mine')
        self.run_it(force=True)
        self.assertNotIn('lily', [voice for voice, _ in self.calls])
        self.assertFalse((self.voiceover / 'lines' / '02_003_2.mp3').exists())

    def test_a_recording_put_beside_ours_is_the_one_heard(self):
        self.run_it()
        for name in ('02_003_2.wav', '02_003_2S.mp3'):
            mine = self.voiceover / 'lines' / name
            mine.write_text('mine')
            self.run_it(force=True)
            self.assertEqual(recording(mine.parent, '02_003_2'), mine)
            mine.unlink()
        self.assertEqual([voice for voice, _ in self.calls].count('lily'), 1)

    def test_force_keeps_the_old_take(self):
        self.run_it(panel='4')
        self.run_it(panel='4', force=True)
        self.assertEqual(len(self.calls), 2)
        self.assertIn('take 2', self.line('02_004_vo'))
        self.assertEqual(len(list((self.voiceover / 'takes/old').iterdir())), 1)

    def test_nothing_is_sent_dry_or_without_every_voice(self):
        self.run_it(dry_run=True)
        self.voices(Gerakl='bill')
        with self.assertRaises(SystemExit) as stop, self.assertLogs(audio.logger, 'ERROR') as log:
            self.run_it()
        self.assertEqual(stop.exception.code, 1)
        self.assertIn('Narrator, Voice', log.output[0])
        (self.voiceover / 'list.json').unlink()
        with self.assertRaises(SystemExit):
            self.run_it()
        self.assertEqual(set(json.loads((self.voiceover / 'list.json').read_text())['voices']), {'Gerakl', 'Voice', NARRATOR})
        self.assertEqual((self.calls, self.text.make_json.call_count), ([], 0))

    def test_every_line_a_lost_take_serves_is_told(self):
        self.film([{'scene_id': 2, 'panels': [{'panel_index': n, 'dialogue': 'Voice (f): А то что?'} for n in (1, 2)]}])
        self.speak = lambda *a, **k: False
        with mock.patch.object(audio, 'OpenRouterLLM', lambda **k: SimpleNamespace(make_speech=self.speak)), \
                self.assertRaises(SystemExit), self.assertLogs(audio.logger, 'ERROR') as log:
            self.run_it()
        self.assertIn('02_001_1, 02_002_1', log.output[-1])

    def test_a_line_the_voice_fails_on_is_told(self):
        with mock.patch.object(self, 'speak', lambda *a, **k: False):
            with mock.patch.object(audio, 'OpenRouterLLM', lambda **k: SimpleNamespace(make_speech=self.speak)), \
                    self.assertRaises(SystemExit) as stop:
                self.run_it(panel='4')
        self.assertEqual(stop.exception.code, 2)
        self.assertEqual(Takes(self.root).by_hand(['02_004_vo']), set())
