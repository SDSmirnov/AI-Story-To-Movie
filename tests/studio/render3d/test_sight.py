"""sight.covered: whom the drawn sketch hides, read from the scene beside it."""
import json
import tempfile
import unittest
from pathlib import Path

import pytest

from lib.studio.geometry.blocking.blocking_sketch import out_of_sight
from lib.studio.geometry.blocking.room_blocking import panel_blocking
from lib.studio.geometry.render3d.sight import CUT, covered
from tests.support import placement_actor, placement_panel

pytest.importorskip('pyvista')


def box(name, x, y, z, half, group='', **kw):
    verts = [(x + i * half, y + j * half, z + k * half) for i in (-1, 1) for j in (-1, 1) for k in (-1, 1)]
    faces = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    return {'name': name, 'verts': verts, 'faces': faces, 'group': group, 'opacity': 1.0, **kw}


BODY = [box(f'raeder-{part}', 0, 10, z, 0.1) for part, z in (('foot', 0.1), ('torso', 1.1), ('head', 1.6))]


class SightTests(unittest.TestCase):
    def seen(self, *meshes, clip=None):
        view = {'position': (0, 0, 1.5), 'target': (0, 10, 1.0), 'hfov': 50, 'width_px': 160, 'height_px': 90, 'clip_start': clip}
        return covered({'view': view, 'meshes': [*BODY, *meshes]}, ['raeder', 'boz'])

    def test_in_the_open_or_with_a_head_over_a_rock_is_seen(self):
        self.assertEqual(self.seen(), {})
        self.assertEqual(self.seen(box('rock-mass', 0, 9, 0.3, 0.9, 'rock')), {})

    def test_inside_a_block_behind_a_person_or_cut_away_is_not(self):
        self.assertEqual(self.seen(box('wooded-ridges-mass', 0, 10, 1, 3, 'wooded-ridges')), {'raeder': 'wooded-ridges'})
        self.assertEqual(self.seen(box('boz-torso', 0, 5, 1, 1.5))['raeder'], 'boz')
        self.assertEqual(self.seen(clip=12.0), {'raeder': CUT})

    def test_glass_and_what_stands_past_them_cover_nobody(self):
        self.assertEqual(self.seen(box('pane', 0, 5, 1, 1.5, 'window', opacity=0.3)), {})
        self.assertEqual(self.seen(box('house', 0, 20, 1, 5, 'house')), {})

    def test_a_panel_names_whom_its_sketch_hides(self):
        hall = {'type': 'Room', 'anchor_points': {'room_m': [8, 10], 'objects': [], 'zones': [{'id': 'mark', 'x': 0.5, 'y': 0.5}]}}
        b = panel_blocking(placement_panel(placement_actor('Jim Raeder', 'mark')), None, {'Hall-View-From-Entrance': hall}.get)
        view = {'position': b.camera.position, 'target': b.camera.target, 'hfov': 50, 'width_px': 160, 'height_px': 90}
        jim = box('jim-raeder-torso', 4, 5, 1.3, 0.1)

        def said(*meshes):
            with tempfile.TemporaryDirectory() as tmp:
                (Path(tmp) / 'a.scene.json').write_text(json.dumps({'view': view, 'meshes': [jim, *meshes]}))
                return out_of_sight(b, Path(tmp) / 'a.png')
        self.assertEqual(said(), [])
        self.assertEqual(said(box('crate-mass', 4, 5, 1.3, 0.4, 'crate')), ['Jim Raeder is in frame, but crate covers them'])
