"""Patches of a finished screenplay: kept only when code sees a problem gone and none new."""
import copy
import json
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from lib.commands import screenplay as commands
from lib.studio.continuity.ledger import Issue
from lib.studio.geometry.blocking.panel_checks import side_notes, unseen_notes
from lib.studio.screenwriter import patcher
from tests.support import placement_actor as actor, placement_panel as panel

HALL = {'room_m': [8, 10], 'room_height_m': 3, 'zones': [{'id': 'mid-zone', 'x': 0.5, 'y': 0.5}], 'objects': [
    {'id': 'far-desk', 'x': 0.5, 'y': 0.85, 'z': 0, 'width_x': 0.2, 'depth_y': 0.08, 'height_m': 0.8, 'placement': 'floor'}]}
REFS = {'Hall-View-From-Entrance': {'type': 'Room', 'anchor_points': HALL}}
WRONG = 'Ned: standing, face to camera, “Go,” he says'  # the hall films him from behind


def story():
    shot = panel(actor('Ned', 'mid-zone', gaze='[far-desk]', position='at [mid-zone]'), camera_position='', camera_side='any',
                 visual_start=WRONG, duration=6,
                 drama_requirements={'shot_scale': 'MS', 'focus_priority': {'primary_target': 'Ned'}})
    shot['state']['place'] = 'Hall'
    return [{'scene_id': 1, 'location': 'Hall', 'environment': {'kind': 'single', 'places': ['Hall']}, 'panels': [shot]}]


def edit(field, old, new, who='', idx=1):
    return {'panel_index': idx, 'character': who, 'field': field, 'old': old, 'new': new}


def patch(*edits, placements=()):
    return {'reason': 'r', 'edits': list(edits), 'placements': list(placements)}


def spot(anchor):
    return {'panel_index': 1, 'character': 'Ned', 'position': f'at [{anchor}]', 'anchor': anchor, 'relation': 'at',
            'target': '', 'distance_m': 0, 'height_m': 0, 'posture': 'standing'}


RIGHT = patch(edit('visual_start', 'face to camera', 'back of head to camera'))


class Model:
    def __init__(self, *replies):
        self.replies, self.asked = list(replies), []

    def make_json(self, prompt, schema=None, max_tokens=0):
        self.asked.append(prompt)
        return {'patches': self.replies.pop(0)}


class SideNotesTests(unittest.TestCase):
    def test_a_text_and_a_camera_that_show_other_sides(self):
        """Unforgiven-v3 S3P10: 'back of head to camera', filmed from the front."""
        for text, turn, odd in (
                ('back of head to camera', 'face toward the camera', True),
                ('back and shoulder nearest lens', 'three-quarter toward the camera, turned to frame-left', True),
                ('face toward lens', 'back of the head to the camera', True),
                ('facing lens', 'three-quarter from behind, turned to frame-left', True),
                ('back of head to camera', 'three-quarter from behind, turned to frame-left', False),
                ('back of head to camera', 'in profile, facing frame-left', False),
                ('spine against the rock, facing the desk', 'back of the head to the camera', False),
                ('back pressed to rock', 'face toward the camera', False)):
            self.assertEqual(bool(side_notes({'visual_start': f'MS\nNed: {text}'}, {'Ned': turn})), odd, (text, turn))
        self.assertEqual(side_notes({'visual_start': WRONG}, {}), [])


class LeftOutTests(unittest.TestCase):
    """Dopusk S2P3: 'Bearded-Partner turns toward the punch', drawn in visual_start, was left out by the camera."""
    def tale(self):
        tale = story()
        shot = tale[0]['panels'][0]
        shot['state'] |= {'must_show': [], 'actors': [*shot['state']['actors'], actor('Kid', 'mid-zone', 'left-of', distance=2, position='at [mid-zone]')]}
        shot['visual_start'] = 'Ned: standing\nKid: standing'
        return tale

    def test_who_the_frame_text_draws_and_the_camera_leaves_out_is_a_problem_must_show_solves(self):
        [problem] = [i for i in patcher.solve(self.tale(), 0, REFS.get, '16:9').issues if 'visual_start draws Kid' in i.message]
        model = Model([patch(edit('must_show', '', 'Kid'))])
        got = patcher.patch_scene(tale := self.tale(), 0, REFS.get, '16:9', model)
        self.assertIn(str(problem), got['patches'][0]['solves'])
        self.assertIn('"must_show": []', model.asked[0])
        self.assertEqual(patcher.apply_all(tale, [got]), (1, []))
        self.assertEqual(tale[0]['panels'][0]['state']['must_show'], ['Kid'])

    def test_a_look_is_its_wearer_and_a_shoulder_or_a_text_camera_is_no_fault(self):
        def noted(line, ots=None):
            p = {'visual_start': line, 'state': {'actors': [{'name': 'Kid', 'visual_ref': 'Kid-Wounded'}]}}
            return bool(unseen_notes(p, SimpleNamespace(poses={'Kid': None}, framed=frozenset(), ots=ots, suffix='View-From-Entrance')))
        self.assertTrue(noted('Kid: standing'))
        self.assertTrue(noted('Kid-Wounded: standing'))
        self.assertFalse(noted('Kid: a shoulder in the foreground', ots='Kid'))
        with mock.patch('lib.studio.geometry.blocking.panel_checks.from_text', return_value=True):
            self.assertFalse(noted('Kid: standing'))

    def test_who_the_text_does_not_draw_or_the_camera_holds_is_none(self):
        for lines in ('Ned: standing', 'Ned: standing\nCONTEXT: Kid behind the camera'):
            tale = self.tale()
            tale[0]['panels'][0]['visual_start'] = lines
            self.assertFalse([i for i in patcher.solve(tale, 0, REFS.get, '16:9').issues if 'draws' in i.message], lines)


class SolveTests(unittest.TestCase):
    def test_who_is_down_after_a_panel_is_checked(self):
        """The three checks of `panel_lint.down_issues`, each by its own fault."""
        def said(posture, action, **was):
            [scene] = tale = story()
            [first] = scene['panels']
            second = copy.deepcopy(first) | {'panel_index': 2}
            first['state']['actors'][0] |= was
            who = second['state']['actors'][0]
            who['placement']['posture'], who['motion_action'] = posture, action
            scene['panels'].append(second)
            return ' | '.join(i.message for i in patcher.solve(tale, 0, REFS.get, '16:9').issues)
        self.assertIn('starts the panel lying, but falls during it', said('lying', 'falls to the floor', motion_action='nods'))
        self.assertIn('start it where they landed', said('standing', 'nods', motion_action='is thrown back by the blast'))
        self.assertIn('ended the panel before lying (end_posture)', said('standing', 'nods', motion_action='falls', end_posture='lying'))


class PatchSceneTests(unittest.TestCase):
    def patched(self, *replies):
        model = Model(*replies)
        return patcher.patch_scene(story(), 0, REFS.get, '16:9', model), model

    def test_a_patch_that_solves_its_problem_is_kept(self):
        got, model = self.patched([RIGHT])
        self.assertEqual([p['changes'] for p in got['patches']], [RIGHT['edits']])
        self.assertIn('face to camera', got['patches'][0]['solves'][0])
        self.assertEqual(got['unsolved'], [])
        self.assertEqual(len(model.asked), 1)

    def test_a_refused_patch_is_asked_for_again_with_the_reason(self):
        got, model = self.patched([patch(edit('pose', '', 'still', 'Ned')), patch(placements=[spot('nowhere')])], [RIGHT])
        self.assertEqual(len(got['patches']), 1)
        self.assertIn('solves none of the problems', model.asked[1])
        self.assertIn('leaves Ned not placed in P1', model.asked[1])  # unplaced, his problem is gone too

    def test_what_no_patch_solves_is_left_unsolved(self):
        got, model = self.patched([patch()], [patch()])
        self.assertEqual((got['patches'], len(got['unsolved']), len(model.asked)), ([], 1, patcher.TRIES))

    def test_a_scene_with_no_problem_asks_nothing(self):
        clean = story()
        clean[0]['panels'][0]['visual_start'] = 'Ned: standing'
        model = Model()
        self.assertEqual(patcher.patch_scene(clean, 0, REFS.get, '16:9', model)['patches'], [])
        self.assertEqual(model.asked, [])


class WorseTests(unittest.TestCase):
    def solved(self, *messages, people=((1, 'Ned', 'in frame'),)):
        return patcher.Solved({}, [Issue(1, 1, 'Ned', m) for m in messages], set(people))

    def test_a_new_problem_or_a_lost_person_outweighs_a_solved_one(self):
        was = self.solved('is 9% high', 'is hidden')
        self.assertEqual(patcher.worse(was, self.solved('is 8% high')), '')  # the same problem, measured anew
        self.assertIn('adds', patcher.worse(was, self.solved('is tilted')))
        self.assertIn('leaves Ned not in frame in P1', patcher.worse(was, self.solved(people=())))
        self.assertIn('solves none', patcher.worse(was, was))


class ChangeTests(unittest.TestCase):
    def test_what_a_patch_may_not_do(self):
        for bad, why in ((edit('visual_start', '“Go,”', '“Stay,”'), 'what is said'), (edit('visual_start', 'e', 'x'), 'exactly once'),
                         (edit('duration', '', '4'), 'longer'), (edit('duration', '', 'long'), 'no number'),
                         (edit('pose', '', 'x'), "person's field"), (edit('camera_side', '', 'rear', 'Ned'), "panel's field"),
                         (edit('sits_on', '', 'sofa', 'Ned'), 'sits_on is one of'),
                         (edit('must_show', '', 'Ned, Kid'), 'Kid is not in P1'), (edit('pose', '', 'x', 'Kid'), 'Kid is not in P1'), (edit('duration', '', '9', idx=7), 'no P7')):
            scene = story()[0]
            with self.assertRaisesRegex(ValueError, why):
                patcher.apply(scene, patcher.changes_of(scene, patch(bad)))

    def test_a_placement_moves_the_sentence_and_the_spot_together(self):
        scene = story()[0]
        patcher.apply(scene, patcher.changes_of(scene, patch(placements=[spot('far-desk')])))
        ned = scene['panels'][0]['state']['actors'][0]
        self.assertEqual((ned['position'], ned['placement']['anchor']), ('at [far-desk]', 'far-desk'))

    def test_a_panel_edited_since_refuses_its_patch_whole(self):
        scenes = story()
        changes = patcher.changes_of(scenes[0], patch(*RIGHT['edits'], edit('camera_side', '', 'rear')))
        scenes[0]['panels'][0]['camera_side'] = 'profile'
        before = copy.deepcopy(scenes)
        done, refused = patcher.apply_all(scenes, [{'scene_id': 1, 'patches': [{'reason': 'r', 'changes': changes}]}])
        self.assertEqual((done, len(refused), scenes), (0, 1, before))


class CommandTests(unittest.TestCase):
    def test_proposing_changes_no_screenplay_and_apply_backs_it_up(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            meta = out / 'animation_metadata.json'
            meta.write_text(json.dumps({'title': 'kept', 'scenes': story()}), encoding='utf-8')
            before = meta.read_text(encoding='utf-8')
            project = SimpleNamespace(output_dir=out, ref_dir=out, character_info=REFS)
            args = dict(style='s', llm='debug', scene='all')
            with mock.patch.multiple(commands, load_project=lambda style: (project, {}, {'image_generation': {'aspect_ratio': '16:9'}}),
                                     load_character_refs=mock.DEFAULT, _make_llm=lambda *a: Model([RIGHT]), cmd_positions=mock.DEFAULT) as m:
                commands.cmd_patch_panels(Namespace(**args, apply=False))
                self.assertEqual(meta.read_text(encoding='utf-8'), before)
                m['cmd_positions'].assert_not_called()
                commands.cmd_patch_panels(Namespace(**args, apply=True))
                self.assertTrue(m['cmd_positions'].call_args[0][0].write)
            data = json.loads(meta.read_text(encoding='utf-8'))
            self.assertIn('back of head', data['scenes'][0]['panels'][0]['visual_start'])
            self.assertEqual(data['title'], 'kept')
            self.assertEqual((out / 'animation_metadata_before_patches.json').read_text(encoding='utf-8'), before)
