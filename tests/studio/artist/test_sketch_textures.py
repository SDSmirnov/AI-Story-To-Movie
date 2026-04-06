"""AI_SKETCH_TEXTURES: which panels get a painted sketch, from which views, and what the render is told of it."""
import dataclasses
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest
from PIL import Image, ImageChops

from lib.studio.artist import panels
from lib.studio.geometry.blocking import sketch_textures as st
from lib.studio.geometry.blocking.blocking import Camera
from lib.studio.geometry.blocking.room_model import RoomBlocking
from lib.studio.geometry.positions.positions import Pose

VIEW = 'Hall-View-From-Entrance'


def _blocking():
    anchors = {'room_m': [6, 8], 'objects': []}
    camera = Camera((3.0, 0.8, 1.6), (3.0, 6.0, 1.5), 50.0, 30.0)
    return RoomBlocking('Hall', 'View-From-Entrance', camera, {'Ann': Pose(0.5, 0.75, 0, 'standing', None, 'placement')},
                        (6, 8), 3.0, anchors, None, (16, 9), 0.0)


def _mode(value):
    return mock.patch.dict(os.environ, {'AI_SKETCH_TEXTURES': value, 'AI_BLOCKING': 'sketch', 'AI_MANNEQUIN_LAYER': ''})


class SwitchTests(unittest.TestCase):
    def test_none_by_default_and_for_an_unknown_value(self):
        with mock.patch.dict(os.environ):
            os.environ.pop('AI_SKETCH_TEXTURES', None)
            self.assertEqual(st.texture_mode(), 'none')
        with _mode('Faded'):
            self.assertEqual(st.texture_mode(), 'faded')
        st._warn_mode.cache_clear()
        with _mode('color'), self.assertLogs(st.logger, 'WARNING') as log:
            self.assertEqual((st.texture_mode(), st.texture_mode()), ('none', 'none'))
        self.assertEqual(len(log.output), 1)


class TexturedTests(unittest.TestCase):
    """A hall whose one view picture is blue on the left and yellow on the right."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        st._pictures.cache_clear()
        self.sketch, self.view = (Path(tmp.name) / n for n in ('hall--sketch.png', 'view.png'))
        Image.new('RGB', (4, 4), 'red').save(self.sketch)
        self.sketch.with_suffix('.scene.json').write_text('{}')
        img = Image.new('RGB', (320, 180), (40, 40, 200))
        img.paste((200, 200, 40), (160, 0, 320, 180))
        img.save(self.view)
        self.project = SimpleNamespace(character_images={VIEW: str(self.view)}, character_info={VIEW: {}}, ref_dir=Path(tmp.name))

    def _textured(self, b=None, panel=None, **kw):
        return st.textured(b or _blocking(), self.sketch, panel or {}, self.project, **kw)

    @pytest.mark.render3d
    def test_the_place_takes_its_pictures_colours_and_people_keep_theirs(self):
        anchors = {'room_m': [6, 8], 'objects': [
            {'id': 'chair-left', 'label': 'Chair', 'x': 0.3, 'y': 0.8, 'z': 0.15, 'width_x': 0.1, 'depth_y': 0.08}]}
        with _mode('faded'):
            path = self._textured(dataclasses.replace(_blocking(), anchors=anchors))
        img = Image.open(path).convert('RGB')
        w, h = img.size
        (r, _, b), (r2, _, b2) = (img.getpixel((int(w * x), h // 4)) for x in (0.3, 0.7))
        self.assertGreater(b, r + 20)
        self.assertGreater(r2, b2 + 20)
        with _mode('gray'):  # nothing but Ann, mid-frame, has colour: not the chair on the left
            r, g, b = Image.open(self._textured(dataclasses.replace(_blocking(), anchors=anchors))).convert('RGB').split()
        colour = ImageChops.subtract(ImageChops.lighter(ImageChops.lighter(r, g), b), ImageChops.darker(ImageChops.darker(r, g), b))
        left, _, right, _ = colour.point(lambda v: 255 * (v > 6)).getbbox()
        self.assertGreater(left, w * 0.4)
        self.assertLess(right, w * 0.6)

    @pytest.mark.render3d
    def test_painted_once_until_forced_or_a_view_picture_changes(self):
        with _mode('gray'):
            path = self._textured()
            self.assertTrue(path.with_suffix('.scene.json').exists())
            path.write_bytes(b'cached')
            self.assertEqual((self._textured(), path.read_bytes()), (path, b'cached'))
            self._textured(force=True)
            self.assertNotEqual(path.read_bytes(), b'cached')
            os.utime(self.view, ns=(1, 1))
            self.assertNotEqual(self._textured(), path)

    def test_plain_when_off_a_car_a_varied_place_or_without_the_engine(self):
        with _mode('none'):
            self.assertEqual(self._textured(), self.sketch)
        with _mode('gray'):
            self.assertEqual(self._textured(b=SimpleNamespace()), self.sketch)
            self.assertEqual(self._textured(panel={'location_variations': [{'place': 'Hall', 'variation': 'winter'}]}), self.sketch)
            self.assertIsNone(st.textured(_blocking(), None, {}, self.project))
            with mock.patch.object(st, 'get_engine') as engine:
                engine.return_value.available.return_value = False
                self.assertEqual(self._textured(), self.sketch)

    def test_plain_when_the_engine_or_the_picture_fails(self):
        with _mode('gray'):
            with mock.patch('lib.studio.geometry.render3d.textures.layers.owners', side_effect=RuntimeError('no context')), \
                    self.assertLogs(st.logger, 'WARNING'):
                self.assertEqual(self._textured(), self.sketch)
            self.view.write_bytes(b'not a png')
            with self.assertLogs(st.logger, 'WARNING'):
                self.assertEqual(self._textured(), self.sketch)

    def test_a_picture_of_another_camera_paints_nothing(self):
        self.view.with_suffix('.sketch.scene.json').write_text(json.dumps({'view': {'position': [3, 40, 1.5], 'target': [3, 41, 1.5]}}))
        with _mode('gray'), self.assertLogs(st.logger, 'WARNING') as log:
            self.assertEqual(self._textured(), self.sketch)
        self.assertIn('camera has moved', log.output[0])

    def test_a_view_flagged_stale_paints_nothing(self):
        self.project.character_images['Hall-View-To-Entrance'] = 'x.png'
        self.assertEqual(list(st._view_pngs(_blocking(), self.project)), [VIEW, 'Hall-View-To-Entrance'])  # the truth view first
        self.project.character_info[VIEW]['needs_regenerate'] = True
        self.assertEqual(list(st._view_pngs(_blocking(), self.project)), ['Hall-View-To-Entrance'])

    def test_a_view_that_never_passed_its_judge_paints_nothing(self):
        for status, painted in (('passed', [VIEW]), ('accepted', [])):
            self.project.character_info[VIEW]['qa'] = {'status': status}
            self.assertEqual(list(st._view_pngs(_blocking(), self.project)), painted)


class PromptTests(unittest.TestCase):
    def _context(self, mode):
        with tempfile.TemporaryDirectory() as tmp:
            pngs = {c: Path(tmp) / f'{c}.png' for c in ('red', 'blue')}
            for colour, png in pngs.items():
                Image.new('RGB', (4, 4), colour).save(png)
            project = SimpleNamespace(character_info={}, character_images={}, ref_dir=Path(tmp))
            with mock.patch.object(panels, 'panel_blocking', return_value=_blocking()), \
                    mock.patch.object(panels, 'panel_sketch', return_value=pngs['red']), \
                    mock.patch.object(panels, 'textured', return_value=pngs['red' if mode == 'none' else 'blue']), \
                    mock.patch.object(panels, '_panel_anchor_context', return_value=''), _mode(mode):
                text, sketch, _ = panels._panel_blocking_context({}, {'panel_index': 1}, project, '16:9')
        return text, sketch.getpixel((0, 0))

    def test_the_render_gets_the_painted_sketch_and_is_told_what_it_shows(self):
        text, pixel = self._context('faded')
        self.assertEqual(pixel, (0, 0, 255))
        self.assertIn("surfaces of IMAGE 1 carry the location's own pictures in faded colour", text)

    def test_a_plain_sketch_has_no_note(self):
        text, pixel = self._context('none')
        self.assertEqual(pixel, (255, 0, 0))
        self.assertNotIn('own pictures', text)
