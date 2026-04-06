"""check-clips: a clip's recognised words against its panel's lines, and whose lips must be closed."""
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from lib.studio.post import clip_check
from lib.studio.post.clip_check import match_lines, silent_faces, whisper_words


def heard(text):
    return [{'word': w, 'start': float(i), 'end': i + 0.9} for i, w in enumerate(text.split())]


class MatchLinesTests(unittest.TestCase):
    def test_misheard_endings_are_still_the_line(self):
        [line], strays = match_lines([('Сцилла', 'Чем богаты, тем и рады.')], heard('Чем богатой, тем и радой.'))
        self.assertEqual((line.start, line.end, strays), (0.0, 3.9, []))

    def test_a_line_nobody_said_and_words_nobody_wrote(self):
        lines, strays = match_lines([('Геракл', 'А это что?'), ('Сцилла', 'Моя половина.')],
                                    heard('А это что? совсем другие слова тут'))
        self.assertEqual([x.start for x in lines], [0.0, None])
        self.assertEqual(strays, ['совсем другие слова тут'])

    def test_a_line_said_out_of_its_turn_is_found(self):
        lines, _ = match_lines([('А', 'Почему прячу? Просто не всем показываю.'), ('Б', 'Чем богаты, тем и рады.')],
                               heard('Чем богаты, тем и рады. Почему прячу? Просто не всем показываю.'))
        self.assertEqual([x.start for x in lines], [5.0, 0.0])

    def test_a_silent_clip_has_every_line_unheard(self):
        lines, strays = match_lines([('А', 'Стой!')], [])
        self.assertEqual(([x.start for x in lines], strays), ([None], []))


class WhisperCacheTests(unittest.TestCase):
    def test_words_are_kept_until_the_clip_or_the_recogniser_changes(self):
        model = mock.Mock(**{'transcribe.return_value': ([SimpleNamespace(words=[SimpleNamespace(word='Стой', start=0, end=1)])], None)})
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(clip_check, 'load_whisper', return_value=model):
            clip, cache = Path(tmp) / 'clip.mp4', Path(tmp) / 'clip.json'
            clip.write_bytes(b'one')
            for name, change, runs in (('small', None, 1), ('small', None, 1), ('medium', None, 2), ('medium', b'other', 3)):
                if change:
                    clip.write_bytes(change)
                with mock.patch.dict(os.environ, AI_WHISPER_MODEL=name):
                    self.assertEqual(whisper_words('ru')(clip, cache)[0]['word'], 'Стой')
                self.assertEqual(model.transcribe.call_count, runs)


class SilentFacesTests(unittest.TestCase):
    def test_only_faces_in_frame_other_than_the_speaker(self):
        actors = [{'name': 'Gerakl', 'in_frame': True, 'lips': 'seen'}, {'name': 'Stsilla', 'in_frame': True, 'lips': 'away'},
                  {'name': 'Haribda', 'in_frame': False}]
        panel = {'state': {'actors': actors}}
        self.assertEqual(silent_faces(panel, 'Stsilla'), ['Gerakl'])
        self.assertEqual(silent_faces(panel, 'Gerakl'), [])
