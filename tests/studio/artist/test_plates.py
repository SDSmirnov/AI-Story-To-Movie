"""Plates (AI_PLATES=1): which panels get one, where its camera stands, when it is shown, how it is rendered, judged, edited."""
import dataclasses
import io
import json
import math
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pytest
from PIL import Image

from lib.studio.artist import plate_prompt, plate_render
from lib.studio.artist.plate_tone import toned
from lib.studio.artist.sheets import _background
from lib.studio.geometry.blocking import sketch_textures
from lib.studio.geometry.blocking.blocking import Camera, projector
from lib.studio.geometry.blocking.boats import Boat
from lib.studio.geometry.blocking.plate_camera import PULL_M, panel_frame, action_points, plate_camera
from lib.studio.geometry.blocking.prompt_block import view_apart_line, view_too_far
from lib.studio.geometry.blocking.room_model import RoomBlocking
from lib.studio.geometry.blocking.sketch_specs import layer_spec, plate_spec, sketch_spec
from lib.studio.geometry.positions.positions import Pose
from lib.studio.geometry.render3d.lens_lines import lens_blockers
from lib.studio.geometry.render3d.textures import Seen
from lib.studio.geometry.views.view_geometry import SAME_SHOT_M
from lib.studio.geometry.views.view_refs import scoped_views
from lib.studio.qa.room_critic import analyze_plate
from lib.studio.refs import plates
from lib.studio.refs.plates import Plate, Shot
from lib.studio.refs.ref_resolver import resolve_panel_refs, resolve_scene_refs
from tests.support import make_project

VIEW = 'Bank-View-Primary'
ROCK = {'id': 'rock', 'label': 'Grey rock', 'x': 0.5, 'y': 0.8, 'z': 0.0, 'width_x': 0.1, 'depth_y': 0.1, 'height_m': 3, 'notes': 'n'}
ANCHORS = {'room_m': [40, 40], 'station': [0.5, 0.05], 'objects': [ROCK], 'zones': []}
SHOT = Shot((20.0, 20.0, 1.6), (20.0, 30.0, 1.6), 50.0)


def _png(colour='grey', size=(160, 90)):
    out = io.BytesIO()
    Image.new('RGB', size, colour).save(out, 'PNG')
    return out.getvalue()


def _blocking(shot=SHOT, scale='WS', poses=None, **kw):
    w, h = ANCHORS['room_m']
    camera = Camera(shot.position, shot.target, shot.hfov, 30.0)
    return RoomBlocking('Bank', 'View-Primary', camera, {'Ann': Pose(0.5, 0.7, 0, 'standing', None, 'placement')} if poses is None else poses,
                        (w, h), 20.0, ANCHORS, None, (16, 9), 0.0, scale=scale, **kw)


def _panel(shot=SHOT, **kw):
    (x, y, z), (tx, ty, tz) = shot.position, shot.target
    return {'panel_index': 1, 'location_references': [VIEW], 'camera_x': x / 40, 'camera_y': y / 40, 'camera_z_m': z,
            'camera_look_x': tx / 40, 'camera_look_y': ty / 40, 'camera_look_z_m': tz, 'camera_hfov': shot.hfov, **kw}


def _moved(dx=0.0, turn=0.0, lens=1.0, back=0.0):
    (x, y, z), a = SHOT.position, math.radians(turn)
    at = (x + dx, y - back, z)
    return Shot(at, (at[0] + 10 * math.sin(a), at[1] + 10 * math.cos(a), z), SHOT.hfov * lens)


class PlateCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = make_project(tmp.name, [(VIEW, 'Outdoor', _png())])
        self.project.character_info[VIEW]['anchor_points'] = json.loads(json.dumps(ANCHORS))
        env = mock.patch.dict(os.environ, {'AI_PLATES': '1'})
        env.start()
        self.addCleanup(env.stop)

    def plate(self, shot=SHOT, status='passed'):
        folder = Path(self.project.ref_dir) / plates.DIRNAME
        folder.mkdir(exist_ok=True)
        name = plates.plate_name('Bank', shot)
        return Plate(name, 'Bank', shot, plate_spec(_blocking(shot))['views'][0], 'the empty bank',
                     plates.source_key('Bank', self.project), status, {}, folder / f'{name}.png').save(_png('green'))

    def shown(self, panel=None):
        return resolve_panel_refs(panel or _panel(), None, self.project).refs[0]


class ScopeTests(PlateCase):
    def test_the_truth_scope_takes_in_the_other_picture_plates_are_drawn_from(self):
        info = self.project.character_info
        info |= {'Bank-View-Opposite': {'type': 'Outdoor'}, 'Bank-View-Ortho-Primary': {'type': 'Outdoor'},
                 'Sky-View-Opposite': {'type': 'Outdoor', 'ground': False}}
        self.assertEqual(scoped_views(self.project, 'truth'), {'bank-view-opposite'})
        self.assertIsNone(scoped_views(self.project, 'all'))
        with mock.patch.dict(os.environ, {'AI_PLATES': ''}):
            self.assertEqual(scoped_views(self.project, 'truth'), set())


class NearTests(unittest.TestCase):
    def test_place_heading_and_lens_each_have_a_limit(self):
        for other, near in ((_moved(0.9), True), (_moved(1.1), False), (_moved(turn=9), True), (_moved(turn=11), False),
                            (_moved(turn=180), False), (_moved(lens=1.2), True), (_moved(lens=1.3), False), (_moved(lens=0.7), False)):
            self.assertIs(other.near(SHOT), near, other)

    def test_cameras_that_differ_in_heading_or_pitch_have_their_own_files(self):
        down = Shot(SHOT.position, (20.0, 30.0, -3.0), 50.0)
        self.assertEqual(len({plates.plate_name('Bank', s) for s in (SHOT, _moved(turn=90), down, _moved(lens=1.5))}), 4)


class ShownTests(PlateCase):
    def test_the_panel_shows_its_plate_under_the_views_name_with_the_plates_text(self):
        made, ref = self.plate(), self.shown()
        self.assertEqual((ref.name, ref.kind, ref.png_path, ref.info['visual_desc']), (VIEW, 'plate', made.png, 'the empty bank'))

    def test_the_view_stays_when_off_or_varied_or_without_a_saved_camera_or_from_another_camera(self):
        self.plate()
        varied = _panel(location_variations=[{'place': 'Bank', 'variation': 'winter'}])
        self.assertIsNone(plates.panel_plate(varied, 'Bank', self.project))
        for panel in (_panel(_moved(3)), _panel(camera_look_z_m=None)):
            self.assertEqual(self.shown(panel).kind, 'base')
        with mock.patch.dict(os.environ, {'AI_PLATES': ''}):
            self.assertEqual(self.shown().kind, 'base')

    def test_only_a_passed_plate_is_shown(self):
        for status in ('failed', 'blocked'):
            self.plate(status=status)
            self.assertEqual(self.shown().kind, 'base')

    def test_stale_once_the_place_or_its_truth_picture_changes(self):
        self.plate()
        rock = self.project.character_info[VIEW]['anchor_points']['objects'][0]
        rock['notes'] = 'reworded'
        self.assertEqual(self.shown().kind, 'plate')
        rock['x'] = 0.6
        self.assertEqual(self.shown().kind, 'base')
        rock['x'] = ROCK['x']
        self.assertEqual(self.shown().kind, 'plate')
        Path(self.project.character_images[VIEW]).write_bytes(_png('red'))
        self.assertEqual(self.shown().kind, 'base')

    def test_the_sketchs_3d_sidecar_is_no_plate(self):
        made = self.plate()
        made.png.with_suffix('.sketch.scene.json').write_text('{"meshes": []}')
        self.assertEqual(self.shown().kind, 'plate')

    def test_a_scene_grid_shares_the_view_not_one_panels_plate(self):
        self.plate()
        scene = {'scene_id': 1, 'panels': [_panel(), {**_panel(_moved(9)), 'panel_index': 2}]}
        self.assertEqual([r.kind for r in resolve_scene_refs(scene, self.project)], ['base'])


    def test_the_sheets_background_is_what_the_render_gets(self):
        scene = {'scene_id': 1, 'panels': []}
        self.assertEqual(_background(_panel(), scene, self.project), (Path(self.project.character_images[VIEW]), 'Primary'))
        made = self.plate()
        self.assertEqual(_background(_panel(), scene, self.project), (made.png, 'Primary (plate)'))
        varied = _panel(location_variations=[{'place': 'Bank', 'variation': 'winter'}])
        with self.assertLogs(level='WARNING'):
            self.assertEqual(_background(varied, scene, self.project), (None, 'Primary (missing)'))
        self.assertEqual(_background({'panel_index': 1}, scene, self.project), (None, ''))

    def test_the_viewers_index_has_the_shown_plate_or_the_failed_one(self):
        self.plate(status='failed')
        far = self.plate(_moved(9), status='failed')
        near = self.plate(_moved(0.8))
        scenes = [{'scene_id': 2, 'panels': [_panel(), {**_panel(_moved(9)), 'panel_index': 2}, {**_panel(_moved(20)), 'panel_index': 3}]}]
        self.project.output_dir.mkdir(exist_ok=True)
        plates.write_index(scenes, self.project)
        root = self.project.output_dir.parent
        index = json.loads((self.project.output_dir / plates.INDEX).read_text())
        self.assertEqual({k: (root / v).resolve() for k, v in index.items()}, {'S002_P01': near.png.resolve(), 'S002_P02': far.png.resolve()})


class BlockingTests(PlateCase):
    def test_the_block_and_the_mannequin_layer_take_the_plates_camera(self):
        made, b = self.plate(), _blocking()
        self.assertTrue(view_too_far(b))
        self.assertIsNotNone(view_apart_line(b))
        b = plates.with_plate(b, _panel(), self.project)
        self.assertFalse(view_too_far(b))
        view = layer_spec(b)['views'][0]
        self.assertEqual(view['position_m'], made.view['position_m'])
        self.assertEqual(len(view['mannequins']), 1)

    def test_what_the_panels_sketch_strikes_stays_struck_without_its_people(self):
        post = {**ROCK, 'id': 'post', 'label': 'Stone post', 'y': 0.55, 'width_x': 0.02, 'depth_y': 0.02}
        b = dataclasses.replace(_blocking(), anchors={**ANCHORS, 'objects': [ROCK, post]})
        full, empty = sketch_spec(b), plate_spec(b)
        self.assertEqual(lens_blockers(full['objects'], full['views'][0]), {'post'})
        self.assertEqual({o['id'] for o in empty['objects']}, {'rock'})
        self.assertEqual(empty['views'][0]['mannequins'], [])

    def test_a_rock_behind_the_panels_camera_does_not_stand_before_the_plates(self):
        behind, beside = ({**ROCK, 'id': i, 'x': 0.55, 'y': y, 'width_x': 0.03, 'depth_y': 0.03} for i, y in (('behind', 0.45), ('beside', 0.5)))
        shore = {**ROCK, 'id': 'shore', 'x': 0.7, 'y': 0.2, 'depth_y': 0.4}
        b = dataclasses.replace(_blocking(), anchors={**ANCHORS, 'objects': [ROCK, behind, beside, shore]})
        self.assertEqual({o['id'] for o in plate_spec(b)['objects']}, {'rock', 'beside', 'shore'})

    def test_a_natural_slope_is_a_ramp_and_a_staircase_keeps_its_steps(self):
        steps = [{'type': 'box', 'x': 0, 'y': -1.5 + i, 'z': 0, 'w': 2, 'd': 1, 'h': 0.5 * (i + 1)} for i in range(4)]
        climb = {**ROCK, 'width_x': 0.05, 'depth_y': 0.1, 'height_m': 2, 'facing_degrees_y': 0, 'category': 'generic',
                 'custom_shape': {'shape': 'steps', 'dims_m': [2, 4, 2], 'operations': steps}}
        for name, parts in (('Worn path', 1), ('Path with stone steps', 4)):
            b = dataclasses.replace(_blocking(), anchors={**ANCHORS, 'objects': [{**climb, 'label': name}]})
            shape = plate_spec(b)['objects'][0]
            self.assertEqual(len(shape['custom_shape']['operations']), parts, name)
        self.assertEqual(len(sketch_spec(b)['objects'][0]['custom_shape']['operations']), 4)

    def test_a_seated_persons_chair_leaves_with_them(self):
        b = _blocking(poses={'Ann': Pose(0.5, 0.7, 0, 'seated', None, 'placement')})
        self.assertIn('chair-ann', {o['id'] for o in sketch_spec(b)['objects']})
        self.assertEqual({o['id'] for o in plate_spec(b)['objects']}, {'rock'})

    def test_a_portrait_panels_plate_is_a_wide_frame_of_its_height(self):
        view = plate_spec(dataclasses.replace(_blocking(_moved(lens=0.5)), aspect=(9, 16)))['views'][0]
        self.assertAlmostEqual(view['width_px'] / view['height_px'], 16 / 9, places=2)
        self.assertGreater(view['hfov_degrees'], 60)

    def test_places_drawn_at_once_take_turns_at_the_engine(self):
        locked = []
        with mock.patch.object(sketch_textures, 'get_engine') as engine, \
                mock.patch.object(sketch_textures, '_place_pictures', return_value=mock.Mock(pictures=[])), \
                mock.patch.object(sketch_textures, 'frame_layout', return_value={}):
            engine.return_value.render.side_effect = lambda jobs: locked.append(sketch_textures._RENDER_LOCK.locked())
            sketch = Path('bank.sketch.png')
            self.assertEqual(sketch_textures.draw_plate(plate_spec(_blocking()), _blocking(), self.project, sketch)[0], sketch)
        self.assertEqual(locked, [True])

    @pytest.mark.render3d
    def test_a_plate_paints_the_next_sketch(self):
        sketch = Path(self.project.ref_dir) / 'bank--sketch.png'
        Image.new('RGB', (4, 4)).save(sketch)
        sketch_textures._pictures.cache_clear()
        with mock.patch.dict(os.environ, {'AI_SKETCH_TEXTURES': 'faded', 'AI_BLOCKING': 'sketch'}):
            before = Image.open(sketch_textures.textured(_blocking(), sketch, _panel(), self.project)).convert('RGB')
            self.plate()
            after = Image.open(sketch_textures.textured(_blocking(), sketch, _panel(), self.project)).convert('RGB')
        r, g, b = after.getpixel((after.width // 4, after.height // 4))
        self.assertGreater(g, max(r, b) + 15)
        self.assertNotEqual(before.tobytes(), after.tobytes())


def _boat(x, y, yaw):
    return Boat('Boat', 'sailing boat', {'x': x / 40, 'y': y / 40, 'yaw': yaw}, '', 0)


class WordsTests(unittest.TestCase):
    def test_a_walls_text_does_not_name_the_cave_a_second_time(self):
        wall = {'id': 'sea-wall', 'label': 'Sheer wall', 'x': 0.9, 'y': 0.5, 'width_x': 0.02, 'depth_y': 1, 'height_m': 28}
        cave = {'id': 'cave-mouth', 'label': 'Cave arch', 'x': 0.9, 'y': 0.5, 'width_x': 0.05, 'depth_y': 0.1, 'height_m': 3}
        cave, post = {**cave, 'opens': 'none'}, {**cave, 'id': 'cave-arch-pillar', 'label': 'Cave-arch pillar', 'custom_shape': {'shape': 'weathered cave pillar'}}
        place = {'room_m': [40, 40], 'objects': [wall, cave, post]}
        says = plate_prompt.landmarks(place, [
            {'id': 'sea-wall', 'description': 'A sheer wall, rising from the beach. Warm stone with fissures; sunlit faces and a broad cave opening.'},
            {'id': 'cave-mouth', 'description': 'A natural arch at about 18.5 m from the near end, its sill 2.4 m up. Door mechanism: no leaf; open.'}])
        self.assertEqual(says, {'sea-wall': 'A sheer wall, rising from the beach. Warm stone with fissures',
                                'cave-mouth': 'A natural arch, its sill 2.4 m up', 'cave-arch-pillar': 'pillar, weathered pillar'})
        self.assertEqual(plate_prompt.names(place), {'sea-wall': 'sea wall', 'cave-mouth': 'cave mouth', 'cave-arch-pillar': 'pillar'})
        place['objects'].append({**wall, 'id': 'pillar'})
        self.assertEqual(len(set(plate_prompt.names(place).values())), 4)


class ToneTests(unittest.TestCase):
    def test_rock_takes_the_truth_pictures_saturation_and_the_sky_stays(self):
        def picture(rock, sky=(90, 150, 220)):
            img = Image.new('RGB', (40, 40), sky)
            img.paste(rock, (0, 20, 40, 40))
            return img
        out = io.BytesIO()
        picture((220, 150, 80)).save(out, 'PNG')
        done = Image.open(io.BytesIO(toned(out.getvalue(), picture((170, 155, 130)))))
        r, g, b = done.getpixel((20, 30))
        self.assertTrue(30 <= r - b <= 75 and r > g > b, (r, g, b))  # 140 before, 40 in the truth picture
        self.assertEqual(done.getpixel((20, 5)), (90, 150, 220))
        self.assertEqual(toned(out.getvalue(), Image.new('RGB', (40, 40), (90, 150, 220))), out.getvalue())


class CameraTests(unittest.TestCase):
    """plate_camera: the panel's camera, pulled back along its heading for the room the action takes."""

    def seen(self, b, cam):
        at = projector(cam)
        return sum(all(0 <= c <= 1 for c in at(p)[:2]) for p in action_points(b))

    def test_a_boat_under_the_lens_gets_its_berth_in_frame(self):
        b = _blocking(boats=(_boat(20, 24.5, 180),), poses={'Ann': Pose(0.5, 0.6, 0, 'standing', None, 'placement')})
        cam = plate_camera(b)
        self.assertLess(self.seen(b, b.camera), len(action_points(b)))
        self.assertEqual(self.seen(b, cam), len(action_points(b)))
        self.assertLess(cam.position[1], b.camera.position[1])
        self.assertLessEqual(math.dist(cam.position, b.camera.position), PULL_M)
        self.assertAlmostEqual(cam.target[0], cam.position[0])  # the heading stays

    def test_the_panels_frame_stays_in_the_plate(self):
        b = _blocking(_moved(lens=0.5), poses={n: Pose(0.5, y, 0, 'standing', None, 'placement') for n, y in (('Ann', 0.56), ('Bob', 0.75))})
        b = dataclasses.replace(b, camera=dataclasses.replace(b.camera, vfov=14.0))  # 16:9
        at = projector(plate_camera(b))
        self.assertTrue(all(0 <= c <= 1 for p in panel_frame(b.camera) for c in at(p)[:2]))

    def test_a_camera_that_holds_the_action_stays(self):
        b = _blocking(_moved(lens=1.3), poses={'Ann': Pose(0.5, 0.75, 0, 'standing', None, 'placement')})
        self.assertEqual(plate_camera(b).position, b.camera.position)

    def test_it_stands_in_no_rock_and_not_right_behind_one(self):
        rock = {**ROCK, 'id': 'behind', 'y': 17 / 40, 'width_x': 0.1, 'depth_y': 0.05, 'height_m': 6, 'placement': 'floor'}
        b = dataclasses.replace(_blocking(boats=(_boat(20, 24.5, 180),)), anchors={**ANCHORS, 'objects': [ROCK, rock]})
        self.assertGreater(plate_camera(b).position[1], 18)
        self.assertLess(plate_camera(b, frozenset({'behind'})).position[1], 18)

    def test_no_rock_beside_its_line_fills_a_side_of_the_frame(self):
        b = _blocking(_moved(lens=1.5), boats=(_boat(20, 24.5, 180),))
        x, y, z = plate_camera(b).position
        pillar = {**ROCK, 'id': 'pillar', 'x': (x + 1.1) / 40, 'y': (y + 1.0) / 40, 'width_x': 1 / 40, 'depth_y': 0.8 / 40, 'height_m': 6,
                  'placement': 'floor'}
        moved = plate_camera(dataclasses.replace(b, anchors={**ANCHORS, 'objects': [ROCK, pillar]}))
        self.assertLess(y, b.camera.position[1])
        self.assertNotEqual(moved.position, (x, y, z))

    def test_the_plate_stays_near_enough_for_every_panel_that_shares_it(self):
        self.assertLessEqual(PULL_M + plates.NEAR_M, SAME_SHOT_M)


class PlanTests(PlateCase):
    def plan(self, *shots, panel=None, force=False, **kw):
        found = [(1, i, _blocking(s, **kw)) for i, s in enumerate(shots, 1)]
        return plate_render.plan_plates(found, {(1, i): {**_panel(s), **(panel or {})} for i, s in enumerate(shots, 1)}, self.project, force)

    def test_near_cameras_share_one_plate_and_the_widest_shot_comes_first(self):
        jobs = self.plan(_moved(9, lens=0.5), SHOT, _moved(0.5))
        self.assertEqual([j.panels for j in jobs], [[(1, 2), (1, 3)], [(1, 1)]])

    def test_none_for_a_close_or_varied_shot_or_one_from_beside_its_view(self):
        self.assertEqual(self.plan(SHOT, scale='CU'), [])
        self.assertEqual(self.plan(SHOT, panel={'location_variations': [{'place': 'Bank', 'variation': 'winter'}]}), [])
        self.assertEqual(self.plan(_moved(back=17.5)), [])

    def test_a_view_turned_away_or_shot_from_elsewhere_is_no_background(self):
        for turn, lens, back, wanted in ((0, 1, 17.5, 0), (30, 1, 17.5, 1), (25, 0.2, 17.5, 0), (0, 1, 14, 1)):
            shot = _moved(turn=turn, lens=lens, back=back)
            b = dataclasses.replace(_blocking(shot), camera=Camera(shot.position, shot.target, shot.hfov, shot.hfov * 9 / 16))
            self.assertEqual(plate_render.wants_plate(b, {}), bool(wanted), (turn, lens, back))

    def test_none_while_the_saved_camera_is_out_of_date(self):
        for panel in ({'camera_x': 0.7}, {'camera_look_z_m': None}):
            with self.assertLogs(plate_render.logger, 'WARNING') as log:
                self.assertEqual(self.plan(SHOT, panel=panel), [])
            self.assertIn('S1 P1', log.output[0])

    def test_a_judged_plate_is_not_paid_for_again_unless_forced(self):
        for status, done in (('passed', True), ('failed', True), ('blocked', False)):
            self.plate(status=status)
            self.assertEqual([j.done for j in self.plan(SHOT)], [done])
            self.assertEqual([j.done for j in self.plan(SHOT, force=True)], [False])

    def test_a_passed_plate_goes_before_a_nearer_failed_one(self):
        self.plate(status='failed')
        made = self.plate(_moved(0.8))
        self.assertEqual(self.plan(SHOT)[0].name, made.name)


def _verdict(score, issue='the cave is on the right'):
    bad = score < 9
    return {'style_score': score, 'architecture_score': score, 'geometry_score': score, 'edit_instructions': [],
            'issues': [{'category': 'geometry', 'severity': 'high', 'object': 'cave', 'expected': 'left', 'observed': issue}] if bad else [],
            'regeneration_prompt': 'MOVE THE CAVE' if bad else ''}


class RenderTests(PlateCase):
    """The engine and both models are stubs; files, prompts and verdicts are real."""

    def setUp(self):
        super().setUp()
        draw = mock.patch.object(plate_render, 'draw_plate', side_effect=self._draw)
        draw.start()
        self.addCleanup(draw.stop)
        self.llm, self.judge = mock.Mock(), mock.Mock()
        self.llm.make_image.side_effect = lambda *a, **k: _png('blue')

    def _draw(self, spec, b, project, sketch):
        Image.new('RGB', (16, 9)).save(sketch)
        return sketch, {'rock': Seen((0.4, 0.3, 0.6, 0.5), 'middle centre, x 40-60%, y 30-50%')}, {VIEW: {
            'rock': Seen((0, 0, 0.09, 0.09), 'top left, x 0-9%, y 0-9%'), 'cave': Seen((0.9, 0, 0.99, 0.09), 'top right, x 90-99%, y 0-9%')}}

    def render(self, *shots, verdicts, force=False):
        self.judge.analyze_image.side_effect = verdicts
        found = [(1, i, _blocking(s)) for i, s in enumerate(shots, 1)]
        jobs = plate_render.plan_plates(found, {(1, i): _panel(s) for i, s in enumerate(shots, 1)}, self.project, force)
        return jobs, plate_render.render_plates(jobs, self.project, self.llm, self.judge)

    def sent(self, k):
        call = self.llm.make_image.call_args_list[k]
        return call.args[0], call.kwargs['refs']

    def test_a_rejected_picture_is_edited_to_match_the_place_and_the_passed_one_is_shown(self):
        _, left = self.render(SHOT, verdicts=[_verdict(4), _verdict(9)])
        self.assertEqual((left, self.llm.make_image.call_count), ([], 2))
        prompt, refs = self.sent(1)
        self.assertIn('<edit>MOVE THE CAVE</edit>', prompt)
        self.assertEqual(refs[0].getpixel((0, 0)), (0, 0, 255))  # the picture itself
        self.assertEqual(self.shown().kind, 'plate')

    def test_the_prompt_numbers_the_images_in_the_order_they_are_sent(self):
        self.render(SHOT, verdicts=[_verdict(4), _verdict(9)])
        for k, first in enumerate(('layout-sketch', 'photograph')):
            prompt, refs = self.sent(k)
            self.assertEqual(re.findall(r'<image n="(\d)" role="([^"]+)"', prompt), [('1', first), ('2', 'view-primary')])
            self.assertEqual(len(refs), 2)
            self.assertTrue(all(isinstance(r, Image.Image) for r in refs))  # no label of its own: the Image API parts them from the images

    def test_each_landmark_is_told_once_with_its_place_here_and_in_the_views(self):
        self.project.character_info[VIEW]['room_vocabulary'] = [
            {'id': 'rock', 'description': 'A grey rock like a tooth about 7 m from the near end. Door mechanism: none.'},
            {'id': 'bank-atmosphere', 'kind': 'room-wide', 'description': 'A cloudless noon.'}]
        self.render(SHOT, verdicts=[_verdict(9)])
        prompt = self.sent(0)[0]
        self.assertIn('<landmark name="rock" where="middle centre, x 40-60%, y 30-50%" true_look_in="view-primary">A grey rock like a tooth</landmark>', prompt)
        self.assertIn('  rock: top left, x 0-9%, y 0-9%', prompt)
        self.assertIn('<out_of_frame>cave</out_of_frame>', prompt)
        self.assertIn('A cloudless noon', prompt)
        self.assertRegex(prompt, '<keep_clear.*a person at the')

    def test_one_place_with_a_detail_off_passes(self):
        for score, left in ((8, 0), (7, 1)):
            self.assertEqual(len(self.render(SHOT, verdicts=[_verdict(score)] * 3, force=True)[1]), left, score)

    def test_a_boats_room_on_the_water_is_named_so(self):
        sea = {'id': 'sea', 'label': 'open sea', 'x': 0.5, 'y': 0.5, 'width_x': 0.5, 'depth_y': 0.5, 'height_m': 0.1}
        for objects, said in (([ROCK, {**sea, 'id': 'beach', 'label': 'pebbles'}], False), ([ROCK, sea], True)):
            b = _blocking(boats=(_boat(20, 27, 180),), poses={})
            text = plate_render._action_room(dataclasses.replace(b, anchors={**ANCHORS, 'objects': objects}), plate_spec(b)['views'][0])
            self.assertIs('m long, on open water, at the' in text, said)

    def test_a_boat_to_float_on_dry_ground_fails_a_plate_scored_nine(self):
        for on, status in (('dry ground', 'failed'), ('open water', 'passed'), ('not visible', 'passed')):
            self.judge.analyze_image.side_effect = [{**_verdict(9), 'berths_seen': [{'object': 'Boat', 'on': on}]}]
            qa = analyze_plate(self.judge, Image.new('RGB', (16, 9)), [], Image.new('RGB', (16, 9)), 'a bank', {}, {'Boat': (0.5, 0.8)}, {}, 0.5, {})
            self.assertEqual(qa['status'], status, on)
        self.assertIn('Boat: img_x 0.50, img_y 0.80', self.judge.analyze_image.call_args.kwargs['prompt'])

    def test_where_the_action_stands_must_be_the_places_own_whatever_the_score(self):
        for seen, status in (('another shape', 'failed'), ('another height', 'failed'), ('missing', 'failed'), ('a detail differs', 'passed'), ('the same', 'passed')):
            self.judge.analyze_image.side_effect = [{**_verdict(9), 'stage_seen': [{'object': 'cave', 'is': seen}]}]
            qa = analyze_plate(self.judge, Image.new('RGB', (16, 9)), [], Image.new('RGB', (16, 9)), 'a bank', {}, {}, {'cave': '2.4 m up'}, 0.5, {})
            self.assertEqual(qa['status'], status, seen)
            self.assertEqual('2.4 m up' in qa['regeneration_prompt'], status == 'failed')

    def camera(self, horizon=0.5, boxes=None, **seen):
        self.judge.analyze_image.side_effect = [{**_verdict(9), **seen}]
        return analyze_plate(self.judge, Image.new('RGB', (16, 9)), [], Image.new('RGB', (16, 9)), 'a bank', {}, {}, {}, horizon, boxes or {})

    def test_a_horizon_off_the_cameras_fails_a_plate_scored_nine(self):
        for horizon, y, visible, status in ((0.4, 0.45, True, 'passed'), (0.4, 0.6, True, 'failed'), (-0.6, 0.35, True, 'failed'),
                                            (-0.05, 0.02, True, 'passed'), (-0.6, 0, False, 'passed'), (0.4, 0, False, 'passed')):
            qa = self.camera(horizon, horizon_seen={'visible': visible, 'img_y': y})
            self.assertEqual(qa['status'], status, (horizon, y, visible))
        self.assertIn('no horizon, no sky', self.camera(-0.6, horizon_seen={'visible': True, 'img_y': 0.3})['regeneration_prompt'])

    def test_landmarks_all_smaller_than_the_sketchs_mean_a_camera_too_far(self):
        boxes = {'rock': (0.2, 0.2, 0.6, 0.6), 'post': (0.7, 0.3, 0.8, 0.7), 'cave': (0.0, 0.0, 0.2, 0.2)}
        def shrunk(k, names=boxes):
            return [{'object': n, 'x0': 0, 'y0': 0, 'x1': (boxes[n][2] - boxes[n][0]) * k, 'y1': (boxes[n][3] - boxes[n][1]) * k} for n in names]
        for seen, status in ((shrunk(1), 'passed'), (shrunk(0.85), 'passed'), (shrunk(0.6), 'failed'), (shrunk(1.6), 'failed'),
                             (shrunk(0.5, ['rock']), 'passed'), (shrunk(0.5, ['rock']) + shrunk(1, ['post', 'cave']), 'passed')):
            self.assertEqual(self.camera(boxes=boxes, boxes_seen=seen)['status'], status, seen)
        self.assertIn('too far', self.camera(boxes=boxes, boxes_seen=shrunk(0.6))['regeneration_prompt'])

    def test_the_request_tells_the_cameras_height_tilt_and_horizon(self):
        self.render(Shot((20.0, 20.0, 1.6), (20.0, 30.0, 1.6), 50.0), verdicts=[_verdict(9)])
        self.assertRegex(self.sent(0)[0], r'<camera>\d\.\d m above the water or the ground, .*the horizon is at y \d+%</camera>')
        self.assertIn('no sky', plate_prompt.camera_words(3.0, -5.0, 10.0, -0.3))
        self.assertAlmostEqual(plate_prompt.horizon_at(-10 * math.tan(math.radians(15)), 10, 30), 0.0)

    def test_the_stage_is_what_stands_by_the_people_or_is_named_by_their_motion(self):
        far = {**ROCK, 'id': 'far', 'x': 0.1}
        sea = {'id': 'sea', 'label': 'open sea', 'x': 0.5, 'y': 0.5, 'width_x': 1, 'depth_y': 1, 'height_m': 0.1}
        b = dataclasses.replace(_blocking(poses={'Ann': Pose(0.5, 0.74, 0, 'standing', None, 'placement')}),
                                anchors={**ANCHORS, 'objects': [ROCK, far, sea]})
        self.assertEqual(plate_render._stage(b), ['rock'])
        self.assertEqual(plate_render._stage(dataclasses.replace(b, needed=frozenset({'far'}))), ['rock', 'far'])

    def test_the_best_of_the_edits_is_kept_unshown_and_not_paid_for_again(self):
        self.llm.make_image.side_effect = [_png('blue'), _png('red'), _png('green')]
        jobs, left = self.render(SHOT, verdicts=[_verdict(4), _verdict(6), _verdict(3)])
        self.assertEqual(left, jobs)
        self.assertEqual(Image.open(jobs[0].plate.png).getpixel((0, 0)), (255, 0, 0))
        self.assertEqual([self.sent(k)[1][0].getpixel((0, 0)) for k in (1, 2)], [(0, 0, 255), (255, 0, 0)])
        self.assertEqual(self.shown().kind, 'base')
        self.render(SHOT, verdicts=[])
        self.assertEqual(self.llm.make_image.call_count, 3)

    def test_a_failed_edit_keeps_the_picture(self):
        self.llm.make_image.side_effect = [_png('blue'), RuntimeError('503')]
        with self.assertLogs(plate_render.logger, 'ERROR'):
            jobs, _ = self.render(SHOT, verdicts=[_verdict(4)])
        self.assertEqual((jobs[0].plate.status, jobs[0].plate.png.exists()), ('failed', True))

    def test_a_fatal_api_error_in_the_judge_or_the_edit_keeps_the_paid_picture(self):
        with self.assertLogs(level='ERROR'):
            self.render(SHOT, verdicts=[SystemExit('402')])
        self.assertEqual([p.status for p in plates.place_plates('Bank', self.project)], ['blocked'])
        self.llm.make_image.side_effect = SystemExit('402')
        with self.assertLogs(level='ERROR'):
            self.render(SHOT, verdicts=[_verdict(4)])
        self.assertEqual([p.status for p in plates.place_plates('Bank', self.project)], ['failed'])

    def test_a_picture_the_judge_never_saw_is_judged_next_time_not_rendered_again(self):
        with self.assertLogs(level='ERROR'):
            jobs, left = self.render(SHOT, verdicts=[RuntimeError('judge down')])
        self.assertEqual((jobs[0].plate.status, left), ('blocked', jobs))
        _, left = self.render(SHOT, verdicts=[_verdict(9)])
        self.assertEqual((left, self.llm.make_image.call_count), ([], 1))

    def test_nothing_is_rendered_over_a_truth_view_that_never_passed(self):
        self.project.character_info[VIEW]['qa'] = {'status': 'accepted'}
        with self.assertLogs(plate_render.logger, 'ERROR'):
            jobs, left = self.render(SHOT, verdicts=[])
        self.assertEqual((left, jobs[0].plate, self.llm.make_image.call_count), (jobs, None, 0))

    def test_the_judge_is_asked_whether_it_is_the_same_place_and_what_to_edit(self):
        self.render(SHOT, verdicts=[_verdict(9)])
        prompt = self.judge.analyze_image.call_args.kwargs['prompt']
        for question in ('DOES IT LOOK LIKE THE SAME PLACE?', 'DOES IT HOLD THE ACTION?', 'WHAT SHOULD BE EDITED IN THE PHOTOGRAPH TO MATCH?'):
            self.assertIn(question, prompt)
