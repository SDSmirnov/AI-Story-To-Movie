"""motion_anchors: where the first frame has the places the motion names, for the video model."""
import os
import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest import mock

from lib.animation.lean_prompt import lean_video_prompt
from lib.animation.prompt_builder import build_video_prompt
from lib.studio.geometry.blocking.annotation import annotate
from lib.studio.geometry.blocking.background_lines import floor_spot
from lib.studio.geometry.blocking.blocking import Camera
from lib.studio.geometry.blocking.room_blocking import panel_blocking
from lib.studio.geometry.blocking.screen_moves import screen_directions
from tests.support import ROOM_VIEWS, placement_actor as actor, placement_panel as panel

HALL = {'room_m': [10, 20], 'room_height_m': 4, 'objects': [
    {'id': 'hall-floor', 'label': 'Floor', 'category': 'patch', 'x': 0.5, 'y': 0.5, 'width_x': 1, 'depth_y': 1},
    {'id': 'far-altar', 'label': 'Altar', 'category': 'table', 'placement': 'floor', 'x': 0.5, 'y': 0.93, 'width_x': 0.2,
     'depth_y': 0.05, 'height_m': 1},
    {'id': 'left-chest', 'label': 'Chest', 'category': 'table', 'placement': 'floor', 'x': 0.04, 'y': 0.4, 'width_x': 0.06,
     'depth_y': 0.05, 'height_m': 0.6}], 'zones': [
    {'id': 'mid-spot', 'x': 0.5, 'y': 0.4}, {'id': 'door-spot', 'x': 0.5, 'y': 0.02},
    {'id': 'altar-spot', 'x': 0.5, 'y': 0.85}]}
REFS = {f'Hall-{v}': {'type': 'Room', **({'anchor_points': HALL} if v == 'View-From-Entrance' else {})} for v in ROOM_VIEWS}


def walks(motion, seconds, action='', horse=None, spots=('altar-spot', 'door-spot'), camera='Static', **ann):
    """The lines of a walk from the altar to the door, past a lens 8 m from its start."""
    def people(spot):
        yield {**actor('Ann', spot, **ann), 'motion_action': action}
        if horse:
            yield {**actor('Grey-Horse', spot), 'motion_action': horse}

    p, after = (panel(*people(spot), ref='Hall-View-From-Entrance', duration=seconds, motion_prompt=motion)
                for spot in spots)
    b, nxt = (panel_blocking(q, None, REFS.get, '16:9') for q in (p, after))
    p['drama_requirements'] = {'movement_intent': {'type': camera}}
    b = replace(b, camera=Camera((5, 9, 1.6), (5, 17, 1.4), 40, 24))
    return screen_directions(p, b, nxt)


def exits(*args, **kw):
    return [line for line in walks(*args, **kw) if 'out of frame' in line]


def annotated(motion, scale='MS', **kw):
    p = panel(actor('Ann', 'mid-spot', gaze='[door-spot]'), ref='Hall-View-From-Entrance', scale=scale, duration=5,
              motion_prompt=motion, drama_requirements={'shot_scale': scale, 'focus_priority': {'primary_target': 'Ann'}}, **kw)
    annotate([{'scene_id': 1, 'panels': [p]}], REFS.get, '16:9')
    return p


class MotionAnchorTests(unittest.TestCase):
    def test_each_place_the_motion_names_is_on_the_frame_or_a_way_out_of_it(self):
        p = annotated('Ann walks toward [door-spot], glances at [left-chest], points back at [far-altar] over [hall-floor].')
        self.assertEqual(p['motion_anchors'], {
            'door-spot': 'out of frame, toward the camera',
            'left-chest': 'out of frame, to the left',
            'far-altar': 'the center of the frame, in the background'})

    def test_the_spot_underfoot_of_a_close_shot_is_below_it(self):
        self.assertEqual(annotated('Ann drops the key on [mid-spot].', 'CU')['motion_anchors'],
                         {'mid-spot': 'out of frame, just below it'})

    def test_a_spot_on_raised_ground_is_at_its_height(self):
        mound = {'id': 'sand-hill', 'label': 'Sand hill', 'placement': 'floor', 'x': 0.5, 'y': 0.8, 'width_x': 0.6,
                 'depth_y': 0.3, 'height_m': 2, 'custom_shape': {'shape': 'grassy hill', 'dims_m': [6, 6, 2], 'operations': [
                     {'type': 'prism', 'x': 0, 'y': 0, 'z': 0, 'w': 6, 'd': 6, 'h': 2, 'w_top': 3, 'd_top': 3}]}}
        yard = SimpleNamespace(anchors={**HALL, 'objects': [mound]}, room_m=(10, 20))
        self.assertGreater(floor_spot(yard, {'id': 'top-spot', 'x': 0.5, 'y': 0.8})[2], 1.5)
        self.assertEqual(floor_spot(yard, {'id': 'mid-spot', 'x': 0.5, 'y': 0.4}), (5, 8, 0))

    def test_no_anchor_in_the_motion_no_legend(self):
        p = annotated('Ann nods.', motion_anchors={'door-spot': 'an older run'}, motion_action='Ann nods at [door-spot].')
        self.assertEqual(p['motion_anchors'], {})
        self.assertNotIn('MOTION ANCHORS', build_video_prompt(p, [], [], 5))

    def test_both_prompts_name_the_place_as_the_motion_does(self):
        p = annotated('Ann walks toward the [door-spot].')
        for prompt in (build_video_prompt(p, [], [], 5), lean_video_prompt(p, [], '', 5)):
            self.assertIn('- the door spot: out of frame, toward the camera', prompt)
            self.assertIn('Ann walks toward the door spot.', prompt)

    def test_a_bare_id_is_a_place_and_a_hyphened_word_is_not(self):
        p = annotated('Ann steps back toward door-spot, her left-hand glove on the far-altar-cloth.')
        self.assertEqual(p['motion_anchors'], {'door-spot': 'out of frame, toward the camera'})
        self.assertIn('- door-spot: out of frame, toward the camera', build_video_prompt(p, [], [], 5))

    def test_a_focus_mark_is_no_place(self):
        p = annotated('Ann nods.', visual_start='BG: [far-altar] [soft], [left-chest] [sharp]')
        self.assertIn('BG: the far altar [soft], the left chest [sharp]', build_video_prompt(p, [], [], 5))

    def test_a_place_only_an_unseen_actor_goes_to_is_not_listed(self):
        p = annotated('Ann nods at [far-altar].\nMax: runs to [door-spot].')
        p['state']['actors'].append({'name': 'Max', 'in_frame': False, 'pos': {'x_m': 5, 'y_m': 0.4}})
        prompt = build_video_prompt(p, [], [], 5)
        self.assertIn('- the far altar:', prompt)
        self.assertNotRegex(prompt, r'- .*door.spot:')

    def test_a_place_out_of_frame_is_not_locked_in_it(self):
        p = annotated('Ann nods.', 'MS')
        p['state']['complete_disposition'] = 'Ann stands between [door-spot] and [far-altar].'
        annotate([{'scene_id': 1, 'panels': [p]}], REFS.get, '16:9')
        locked = next(line for line in build_video_prompt(p, [], [], 5).splitlines() if line.startswith('Locked'))
        self.assertIn('far-altar', locked)
        self.assertNotIn('door-spot', locked)
        self.assertIn('door-spot', p['state']['anchor_refs'])  # the panel's render and QA still read it


class WalkByActionTests(unittest.TestCase):
    def test_who_falls_leans_or_turns_where_they_are_does_not_walk_out(self):
        for stays in ('takes the round, folds over her gut and collapses onto her side', 'turns her head toward [door-spot]',
                      'rolls her shoulders and moves her hand', 'stays limp beside the [walk-in-closet]'):
            self.assertEqual(exits('', 5, action=stays), [], stays)

    def test_who_travels_or_has_no_action_written_does(self):
        for goes in ('scrambles up and runs toward the door', 'slips through into the hallway', 'trudges along [far-altar]', ''):
            self.assertEqual(len(exits('', 5, action=goes)), 1, goes)

    def test_nor_does_who_stays_out_of_the_frame_come_in(self):
        back = {'spots': ('door-spot', 'altar-spot')}
        self.assertFalse(any('enters' in line for line in walks('', 5, 'shifts her weight in the doorway', **back)))
        self.assertTrue(any('enters' in line for line in walks('', 5, 'walks in to the altar', **back)))

    def test_a_rider_leaves_with_the_horse(self):
        for horse, riders in (('gallops to [door-spot]', 1), ('stands still', 0)):
            found = exits('', 5, 'leans forward', horse, position='in the saddle of Grey-Horse')
            self.assertEqual(sum(line.startswith('Ann') for line in found), riders, horse)

    def test_a_rider_on_a_motorcycle_rides_out(self):
        [line] = exits('', 5, 'rides to [door-spot]', position='astride the Motorcycle at [altar-spot]')
        self.assertTrue(line.startswith('Ann rides out of frame'), line)


class MovingCameraTests(unittest.TestCase):
    def test_an_exit_is_told_only_of_the_camera_it_was_reckoned_for(self):
        """Oldie S3P7: 'the camera holds and does not follow' beside 'Camera move: Lateral truck'."""
        told = {move: exits('', 5, 'runs to [door-spot]', camera=move) for move in
                ('Static', 'Handheld-shake', 'Dolly-in', 'Slow Dolly-in', 'Truck', 'Pan', 'Tilt', 'Dolly-out', 'Pedestal')}
        still, closing = 'Ann walks out of frame past the camera on the left; the camera holds and does not follow.', \
            'Ann walks out of frame past the camera on the left.'
        self.assertEqual(told, {'Static': [still], 'Handheld-shake': [still], 'Dolly-in': [closing], 'Slow Dolly-in': [closing],
                                **dict.fromkeys(('Truck', 'Pan', 'Tilt', 'Dolly-out', 'Pedestal'), [])})

    def views(self, move, env=None):
        with mock.patch.dict(os.environ, {'VIDEO_EXTRA_TURN_REFS': env} if env else {}):
            if not env:
                os.environ.pop('VIDEO_EXTRA_TURN_REFS', None)
            p = panel(actor('Ann', 'altar-spot'), ref='Hall-View-From-Entrance', scale='MS', duration=5,
                      motion_prompt='Ann walks through [door-spot].', drama_requirements={
                          'shot_scale': 'MS', 'focus_priority': {'primary_target': 'Ann'}, 'movement_intent': {'type': move}})
            p['state']['actors'][0]['motion_action'] = 'walks to [door-spot]'
            annotate([{'scene_id': 1, 'panels': [p]}], REFS.get, '16:9')
            return p.get('video_location_references') or []

    def test_the_views_a_panning_camera_reaches_go_with_its_clip(self):
        self.assertTrue(self.views('Truck'))
        self.assertEqual(self.views('Static'), [])
        self.assertEqual(self.views('Truck', '0'), [])
        self.assertTrue(self.views('Static', '1'))


class ExitInTimeTests(unittest.TestCase):
    def test_only_who_gets_to_the_frame_edge_in_the_clip_walks_out(self):
        self.assertEqual(exits('Ann walks 3 steps toward [door-spot] at 1.4 m/s.', 3), [])
        self.assertEqual(len(exits('Ann runs to [door-spot] at 6.5 m/s.', 3)), 1)
        self.assertEqual(len(exits('Ann walks to [door-spot] at 1.4 m/s.', 15)), 1)
        self.assertEqual(len(exits('Ann runs to [door-spot] at 5 m/s.', 2)), 1)  # past the edge, not yet at the door

    def test_with_no_pace_stated_a_run_is_the_limit(self):
        self.assertEqual(len(exits('Ann runs to [door-spot].', 3)), 1)
        self.assertEqual(exits('Ann runs to [door-spot].', 0.5), [])
