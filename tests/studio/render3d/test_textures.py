"""Painting a sketch with view pictures: which pictures fit their geometry, and where their pixels land."""
import dataclasses
import unittest
from unittest import mock

import pytest

np = pytest.importorskip('numpy')

from lib.studio.geometry.render3d import textures
from lib.studio.geometry.render3d.scene import Mesh, Scene, View
from lib.studio.geometry.render3d.textures import Picture, usable

W, H = 64, 36
NORTH = View((0.0, 0.0, 1.5), (0.0, 1.0, 1.5), 60.0, W, H)
SOUTH = dataclasses.replace(NORTH, target=(0.0, -1.0, 1.5))


def picture(name='A', view=NORTH, shade=0.5, depth=5.0, anchored=0.5):
    image = np.full((H, W, 3), shade, np.float32)
    image[:, W // 2:] = (1, 0, 0)
    flat = np.full((H, W), depth, np.float32)
    return Picture(name, image, view, ['wall'], np.zeros((H, W), int), flat, flat, np.zeros((H, W), bool), frozenset(), anchored)


def seen(p, point, own=True):
    points = np.broadcast_to(np.array(point, float), (3, 3, 3)).copy()
    points[..., 0] += np.linspace(-0.05, 0.05, 3)
    points[..., 2] += np.linspace(0.05, -0.05, 3)[:, None]
    rays = points - np.array(p.view.position)
    rays /= np.linalg.norm(rays, axis=-1, keepdims=True)
    colour, trust, _ = p.sample(points, rays, np.zeros((3, 3), bool), own)
    return colour[1, 1], trust[1, 1]


class SampleTests(unittest.TestCase):
    def test_a_point_takes_the_pixel_its_view_sees_it_at(self):
        right, trust = seen(picture(), (1.0, 5.0, 1.5))
        np.testing.assert_allclose(right, (1, 0, 0), atol=1e-6)
        self.assertGreater(trust, 0.5)
        np.testing.assert_allclose(seen(picture(), (-1.0, 5.0, 1.5))[0], (0.5, 0.5, 0.5), atol=1e-6)

    def test_a_hidden_point_or_one_behind_the_camera_takes_nothing(self):
        self.assertEqual(seen(picture(), (1.0, 9.0, 1.5))[1], 0)
        self.assertEqual(seen(picture(), (1.0, -5.0, 1.5))[1], 0)

    def test_what_stands_just_off_its_anchor_is_not_painted_on_the_wall_behind(self):
        p = dataclasses.replace(picture(), near=np.full((H, W), 2.0, np.float32))
        self.assertEqual(seen(p, (1.0, 5.0, 1.5))[1], 0)

    def test_another_views_sky_is_not_painted_on_a_wall(self):
        p = dataclasses.replace(picture(), sky=np.ones((H, W), bool))
        self.assertEqual(seen(p, (1.0, 5.0, 1.5), own=False)[1], 0)
        self.assertGreater(seen(p, (1.0, 5.0, 1.5))[1], 0)


class UsableTests(unittest.TestCase):
    def test_a_view_without_objects_or_inside_one_is_left_out(self):
        kept, dropped = usable([picture('A'), picture('B', anchored=0.0), picture('C', depth=0.5)])
        self.assertEqual([p.name for p in kept], ['A'])
        self.assertIn('no anchored object', dropped['B'])
        self.assertIn('inside an object', dropped['C'])

    def test_one_picture_for_two_headings_paints_only_the_first(self):
        kept, dropped = usable([picture('A'), picture('B', SOUTH), picture('C', SOUTH, shade=0.1)])
        self.assertEqual([p.name for p in kept], ['A', 'C'])
        self.assertIn('the picture of A', dropped['B'])

    def test_views_that_look_the_same_way_may_look_alike(self):
        self.assertEqual(len(usable([picture('A'), picture('B')])[0]), 2)


class GroundTests(unittest.TestCase):
    def test_a_path_level_with_the_grass_lies_on_top_of_it(self):
        def slab(name, w):
            return Mesh(name, [(0, 0, 0.1), (w, 0, 0.1), (w, 9, 0.1), (0, 9, 0.1)], [(0, 1, 2, 3)], (0.5, 0.5, 0.5), group=name)
        path, grass = textures._stacked([slab('path', 1), slab('grass', 9)])
        self.assertGreater(path.verts[0][2], grass.verts[0][2])

    def test_open_water_no_picture_shows_is_blue_not_the_grey_of_its_foam(self):
        p = dataclasses.replace(picture(), names=['strait'], low=frozenset({'strait'}))
        self.assertLess(np.ptp(textures.Pictures([dataclasses.replace(p, image=np.full((H, W, 3), 0.5))]).tones['strait']), 0.01)
        r, _, b = textures.Pictures([p], frozenset({'strait'})).tones['strait']
        self.assertGreater(b, r + 0.2)


class PlainTests(unittest.TestCase):
    @pytest.mark.render3d
    def test_the_guide_of_an_empty_place_has_no_scrap_of_a_photograph(self):
        def slab(name, *verts):
            return Mesh(name, list(verts), [(0, 1, 2, 3)], (0.5, 0.5, 0.5), group=name)
        scene = Scene([slab('ground', (-20, 0, 0.0), (20, 0, 0.0), (20, 40, 0.0), (-20, 40, 0.0)),
                       slab('rock', (-2, 8, 0), (2, 8, 0), (2, 8, 3), (-2, 8, 3))], View((0.0, 0.0, 1.5), (0.0, 1.0, 1.5), 60.0, 320, 180), True)
        shot = np.full((180, 320, 3), 128, np.uint8)
        shot[150:170, 100:140] = shot[80:90, 150:170] = 0  # a shadow on the ground, a crack in the rock
        with mock.patch.object(textures.Image, 'open') as opened:
            opened.return_value.__enter__.return_value = textures.Image.fromarray(shot)
            pictures = textures.Pictures([Picture.load('A', 'a.png', scene)])
        self.assertLess(np.asarray(pictures.paint(scene, lambda m: True, '', 1.0, 1.0), int).min(), 30)
        plain = np.asarray(pictures.plain(scene), int)
        self.assertLess(np.ptp(plain[148:175, 10:310]), 12)
        self.assertGreater(plain.min(), 40)


class OutlineTests(unittest.TestCase):
    def test_objects_part_by_a_line_and_a_single_ones_blocks_do_not(self):
        owner = np.zeros((4, 6), int)
        owner[:, 3:] = 1
        line = textures._borders(owner)
        self.assertEqual([set(line[:, x]) for x in range(6)], [{1.0}, {1.0}, {1.0}, {0.5}, {1.0}, {1.0}])

    def test_an_arch_is_dark_between_its_sides_but_not_over_what_stands_before_it(self):
        arch, z = np.zeros((3, 7), bool), np.full((3, 7), 9.0)
        arch[0, 1:6] = arch[:, 1] = arch[:, 5] = True
        z[arch], z[2, 3] = 5, 2
        self.assertEqual(textures._inside(arch, z).astype(int).tolist(), [[0] * 7, [0, 0, 1, 1, 1, 0, 0], [0, 0, 1, 0, 1, 0, 0]])
        self.assertFalse(textures._inside(arch & False, z).any())


class LayoutTests(unittest.TestCase):
    def test_what_stands_where_largest_first_less_specks_and_strangers(self):
        owner = np.zeros((H, W), int)
        owner[:12, :20], owner[30, 40], owner[20:, 50:] = 1, 2, 3
        with mock.patch.object(textures.layers, 'owners', return_value=(['sea', 'rock', 'speck', 'boat'], owner)):
            layout = textures.frame_layout(Scene([], NORTH), {'sea', 'rock', 'speck'})
        self.assertEqual(list(layout), ['sea', 'rock'])
        self.assertRegex(layout['sea'].words, r'^middle centre, x 0-\d+%, y 0-\d+%, at the bottom edge x 0-77%$')
        self.assertRegex(layout['rock'].words, r'^top left, x 0-\d+%, y 0-\d+%$')
