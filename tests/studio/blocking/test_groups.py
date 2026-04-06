"""A group is one actor of several people (a card's headcount): drawn, counted and named as that many."""
import dataclasses
import math
import unittest

from lib.studio.geometry.blocking.in_frame import in_shot
from lib.studio.geometry.blocking.lens_clearance import _blocked_by, opened
from lib.studio.geometry.blocking.mannequins import _head
from lib.studio.geometry.blocking.prompt_block import blocking_block
from lib.studio.geometry.blocking.room_blocking import panel_blocking
from lib.studio.geometry.blocking.sketch_specs import sketch_spec

ANCHORS = {'room_m': [30, 50], 'zones': [{'id': 'lawn', 'x': 0.5, 'y': 0.5}, {'id': 'reeds-spot', 'x': 0.2, 'y': 0.5}], 'objects': [
    {'id': 'reeds', 'category': 'hedge', 'x': 0.2, 'y': 0.5, 'width_x': 0.2, 'depth_y': 0.4, 'height_m': 2},
    {'id': 'bench', 'category': 'bench', 'x': 0.55, 'y': 0.5, 'width_x': 0.05, 'depth_y': 0.02, 'height_m': 0.9}]}


def bodies(headcount, worn=None, at='lawn', position='', others=(), formation=None):
    refs = {'Gang': {'name': 'Gang', 'type': 'Character', 'headcount': headcount},
            'Gang-Wet': {'name': 'Gang-Wet', 'type': 'Character', 'character_ref': 'Gang', 'headcount': worn},
            **{f'Park-{s}': {'name': f'Park-{s}', 'type': 'Outdoor'} for s in ('View-Primary', 'View-Opposite')}}
    refs['Park-View-Primary']['anchor_points'] = ANCHORS
    gang = {'name': 'Gang', 'visual_ref': 'Gang-Wet' if worn else 'Gang', 'in_frame': True, 'pose': 'standing',
            'position': position, 'placement': {'anchor': at, 'relation': 'at', 'posture': 'standing'}, **({} if formation is None else {'formation': formation})}
    b = panel_blocking({'panel_index': 1, 'scale': 'WS', 'location_references': ['Park-View-Primary'],
                        'state': {'actors': [gang, *others]}, 'drama_requirements': {'focus_priority': {'primary_target': 'Gang'}}},
                       None, refs.get, '16:9')
    return b, sketch_spec(b)['views'][0]['mannequins']


class GroupTests(unittest.TestCase):
    def test_a_gang_of_three_is_three_mannequins_of_one_colour_abreast(self):
        b, three = bodies(3)
        self.assertEqual(len({m['id'] for m in three}), 3)
        self.assertEqual(len({tuple(m['color']) for m in three}), 1)
        first, *rest = (m['hip'] for m in three)
        self.assertEqual([round(math.dist(first, p), 2) for p in rest], [0.6, 0.6])
        self.assertIn('(3 people, standing', blocking_block(b))
        self.assertIn('Frame inventory: 3 people', blocking_block(b))

    def test_one_person_and_a_card_without_a_headcount_are_one(self):
        for headcount in (1, None):
            b, one = bodies(headcount)
            self.assertEqual(len(one), 1)
            self.assertNotIn('people, standing', blocking_block(b))

    def test_a_look_that_forgot_the_headcount_is_as_many_as_its_base(self):
        self.assertEqual(len(bodies(3, worn=1)[1]), 3)

    def test_a_crowd_is_not_drawn_whole(self):
        self.assertEqual(len(bodies(40)[1]), 5)


class FormationTests(unittest.TestCase):
    """Dopusk S1P1, S7P7, S9P1: a ring, two walls and a skirmish line were all drawn as five people shoulder to shoulder."""
    JANE = {'name': 'Jane', 'in_frame': True, 'pose': 'standing', 'placement': {'anchor': 'lawn', 'relation': 'at', 'posture': 'standing'}}

    def spots(self, position, *others, heads=5, formation=None):
        b, _ = bodies(heads, position=position, others=others, formation=formation)
        return [(*p.metres(b.room_m), p.facing_deg) for p in b.poses['Gang'].members], b

    def test_a_ring_closes_on_whom_it_is_around(self):
        spots, b = self.spots('at [lawn], in a ring around Jane', self.JANE)
        jo = b.poses['Jane'].metres(b.room_m)
        self.assertEqual({round(math.dist(s[:2], jo), 1) for s in spots}, {1.5})
        sides = {(x > jo[0], y > jo[1]) for x, y, _ in spots}
        self.assertGreaterEqual(len(sides), 3)
        for x, y, deg in spots:  # everyone looks in
            self.assertGreater(math.sin(math.radians(deg)) * (jo[0] - x) - math.cos(math.radians(deg)) * (jo[1] - y), 1.4)

    def test_people_along_both_walls_face_each_other(self):
        spots, _ = self.spots('at [lawn], along both walls')
        self.assertEqual({round(x, 1) for x, *_ in spots}, {0.6, 29.4})
        self.assertEqual({round(deg) for *_, deg in spots}, {90, 270})

    def test_the_stated_formation_stands_as_its_words_would(self):
        for formation, words in (('ring', 'in a ring around Jane'), ('both-sides', 'along both walls'), ('line', 'in a line'),
                                 ('scattered', 'scattered'), ('together', '')):
            told = {'ring': 'around Jane', 'both-sides': 'along the walls'}.get(formation, '')
            self.assertEqual(self.spots(f'at [lawn], {told}', self.JANE, formation=formation)[0],
                             self.spots(f'at [lawn], {words}', self.JANE)[0], formation)

    def test_the_stated_formation_wins_over_the_words(self):
        self.assertEqual(self.spots('at [lawn], in a line', formation='together')[0], self.spots('at [lawn]')[0])
        for unknown in ('', 'wedge'):
            self.assertEqual(self.spots('at [lawn], in a line', formation=unknown)[0], self.spots('at [lawn], in a line')[0])

    def test_a_place_or_what_is_around_them_is_no_formation(self):
        for position in ('at [lawn], by [arena-chalk-circle]', 'at [lawn], surrounded by trees', 'at [lawn], on the opposite side of the street',
                         'at [lawn]; hands hanging loosely', 'at [lawn], behind [timber-barricade-row]', "at [lawn], behind Jim's line"):
            self.assertEqual(self.spots(position)[0], self.spots('at [lawn]')[0], position)

    def test_a_line_is_wider_than_a_huddle(self):
        def width(position):
            return max(x for x, *_ in self.spots(position)[0]) - min(x for x, *_ in self.spots(position)[0])
        self.assertAlmostEqual(width('in a skirmish line'), 4.8)
        self.assertAlmostEqual(width('at [lawn]'), 2.4)

    def test_people_all_around_are_no_partner_of_a_two_shot(self):
        """Dopusk S1P1: the men along both walls pulled a medium shot from behind 4 m back, or round to the front."""
        self.assertTrue(self.spots('at [lawn], along both walls')[1].poses['Gang'].surrounds)
        self.assertFalse(self.spots('at [lawn], in a line')[1].poses['Gang'].surrounds)

    def test_a_ring_opens_for_the_lens(self):
        """Dopusk S9P4: the camera stood in a man of the ring, S9P1's in the reeds to see past another."""
        spots, b = self.spots('at [lawn], in a ring around Jane', self.JANE)
        jane, gang = b.poses['Jane'], dataclasses.replace(b.poses['Gang'], company=())
        ring = dataclasses.replace(gang, x=0.5, y=0.6, facing_deg=180, company=((0.5, 0.9, 0), (0.45, 0.8, 90)))
        poses = {'Jane': dataclasses.replace(jane, x=0.5, y=0.8), 'Gang': ring}
        left = opened(poses, (15.0, 10.0, 1.6), ['Jane'], b.room_m)['Gang'].members  # past the man at y = 18 m
        self.assertEqual([(p.x, p.y) for p in left], [(0.5, 0.9), (0.45, 0.8)])

    def test_every_one_of_a_group_can_hide_someone(self):
        _, b = self.spots('at [lawn], in a line')
        behind = {**b.poses, 'Jane': dataclasses.replace(b.poses['Gang'], x=17.4 / 30, y=0.7, company=())}
        lens = (17.4, 5.0, 1.6)  # past the end man of the line, 2.4 m from the first
        self.assertEqual(_blocked_by(lens, _head(behind['Jane'], b.room_m), behind, b.room_m, 'Jane'), ['Gang'])

    def test_a_frame_with_a_part_of_them_counts_that_part(self):
        _, b = self.spots('at [lawn], in a line')
        near = dataclasses.replace(b, camera=dataclasses.replace(b.camera, position=(15.0, 22.0, 1.5), target=(15.0, 25.0, 1.5)))
        self.assertEqual(in_shot(b, 'Gang'), 5)
        self.assertLess(in_shot(near, 'Gang'), 5)


class GreeneryTests(unittest.TestCase):
    def test_reeds_are_drawn_unless_someone_is_in_them(self):
        """Drawn over whoever hides in them; without the rule Oldie.Carp's pines were gone from every sketch."""
        drawn = [{o['id'] for o in sketch_spec(bodies(1, at=at)[0])['objects']} for at in ('lawn', 'reeds-spot')]
        self.assertEqual([('reeds' in ids, 'bench' in ids) for ids in drawn], [(True, True), (False, True)])
