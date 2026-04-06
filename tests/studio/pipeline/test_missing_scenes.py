"""Stages after the screenplay say which planned scenes it lost."""
import json
import tempfile
import unittest
from pathlib import Path

from lib.studio.artist.render_utils import missing_scenes


class MissingScenesTests(unittest.TestCase):
    def lines(self, planned, written):
        with tempfile.TemporaryDirectory() as tmp:
            plan = {'episodes': [{'episode_id': i, 'scenes': [{}] * n} for i, n in enumerate(planned, 1)]}
            (Path(tmp) / 'animation_episodes.json').write_text(json.dumps(plan))
            return [m.split(';')[0] for m in missing_scenes(Path(tmp), [{'episode_id': e} for e in written])]

    def test_a_lost_scene_and_a_lost_episode_are_named(self):
        self.assertEqual(self.lines([1, 1, 2], [1, 2, 3]), ['Episode 3: 1 of 2 planned scenes written'])
        self.assertEqual(self.lines([1, 2, 1], [1, 3]), ['Episode 2: 0 of 2 planned scenes written'])

    def test_all_written_or_later_episodes_not_reached_is_fine(self):
        self.assertEqual(self.lines([1, 2], [1, 2, 2]), [])
        self.assertEqual(self.lines([1, 2], [1]), [])

    def test_an_episode_without_a_number_is_passed_over(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / 'animation_episodes.json').write_text('{"episodes": [{"scenes": [{}]}]}')
            self.assertEqual(missing_scenes(Path(tmp), [{'episode_id': 1}]), [])

    def test_no_plan_says_nothing(self):
        self.assertEqual(missing_scenes(Path('/nonexistent'), [{'episode_id': 1}]), [])
