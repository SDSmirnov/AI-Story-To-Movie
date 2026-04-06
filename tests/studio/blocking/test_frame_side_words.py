"""'Name: frame-left' in the panel's text says where the computed camera sees them."""
import unittest
from dataclasses import replace

from lib.studio.geometry.blocking.annotation import with_sides
from tests.studio.blocking.test_room_blocking_far_figures import FarFigureTests


class FrameSideWordsTests(unittest.TestCase):
    def fix(self, start, end='', x=0.1, movement=''):
        b = FarFigureTests().blocking()
        b = replace(b, framed=frozenset({'Hero'}), poses={'Hero': replace(b.poses['Hero'], x=x, y=0.5)}, scale='WS')
        panel = {'visual_start': start, 'visual_end': end, 'state': {'actors': [{'name': 'Hero', 'visual_ref': 'Hero-Coat'}]},
                 'drama_requirements': {'movement_intent': {'type': movement}}}
        return with_sides(panel, b), panel

    def test_a_mirrored_side_is_put_right_and_told(self):
        notes, panel = self.fix('WS 35mm\nHero: frame-right BG, SIDE\nLIGHT: sun from frame-right', 'Hero-Coat: frame-right BG')
        self.assertEqual(panel['visual_start'], 'WS 35mm\nHero: frame-left BG, SIDE\nLIGHT: sun from frame-right')
        self.assertEqual(panel['visual_end'], 'Hero-Coat: frame-left BG')
        self.assertEqual(notes, ['visual_start had Hero frame-right, this camera sees them frame-left'])

    def test_a_true_side_and_a_walk_across_stay(self):
        notes, panel = self.fix('Hero: frame-left FG', 'Hero: frame-right FG')
        self.assertEqual((notes, panel['visual_start'], panel['visual_end']), ([], 'Hero: frame-left FG', 'Hero: frame-right FG'))

    def test_someone_the_camera_does_not_place_is_left_alone(self):
        self.assertEqual(self.fix('Ann: frame-right FG')[0], [])
