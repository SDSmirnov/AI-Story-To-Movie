"""Pass 3 and its lint read the frame the blocking computed, as Pass 2 drew it, not Pass 1A's in_frame flags."""
import copy
import unittest
from unittest import mock


from lib.studio.screenwriter import scenes
from lib.studio.screenwriter.passes import framed_state


def actor(name, in_frame, ref=None):
    return {'name': name, 'visual_ref': ref or name, 'in_frame': in_frame}


P1A = {'panels': [
    {'panel_index': 1, 'motion_action': '', 'state': {'actors': [actor('Alisa', False), actor('Ruslan', True)]}},
    {'panel_index': 2, 'motion_action': '', 'state': {'actors': [actor('Alisa', True, 'Alisa-Coat'),
                                                                 actor('Driver', True)]}},
    {'panel_index': 3, 'motion_action': '', 'state': {'actors': [actor('Alisa', True)]}}]}
FRAMING = {1: ({'Alisa'}, {'Ruslan'}), 2: ({'Driver'}, {'Alisa-Coat'})}


def flags(p1a):
    return [[a['in_frame'] for a in p['state']['actors']] for p in p1a['panels']]


class FramedStateTests(unittest.TestCase):
    def test_blocking_flags_replace_pass_1a_on_a_copy(self):
        """Panel 3 has no blocking; Pass 1A itself is untouched."""
        self.assertEqual(flags(framed_state(P1A, FRAMING)), [[True, False], [False, True], [True]])
        self.assertEqual(flags(P1A), [[False, True], [True, True], [True]])

    def test_an_unplaced_actor_keeps_its_flag(self):
        framing = {1: (set(), {'Ruslan'})}
        self.assertEqual(flags(framed_state(P1A, framing))[0], [False, False])
        self.assertIsNone(framed_state(None, FRAMING))


class GenerateSceneWiringTests(unittest.TestCase):
    def test_pass_3_and_its_lint_get_the_blocking_flags(self):
        seen = {}
        p1 = {'panels': [{'panel_index': 1}]}
        p1a = {'panels': [P1A['panels'][0]]}

        def pass3(spec, p1_, p1a_, *args, **kwargs):
            seen['pass3'] = flags(p1a_)
            return {'panels': [{'panel_index': 1, 'motion_prompt': '', 'dialogue': ''}]}

        def lint(r, scene_id, p1a_, *args):
            seen['lint'] = flags(p1a_)
            return []

        with mock.patch.object(scenes, '_pass1_architecture', return_value=p1), \
                mock.patch.object(scenes, '_pass1a_state', return_value=p1a), \
                mock.patch.object(scenes, '_pass1b_disposition', return_value=None), \
                mock.patch.object(scenes, '_enforce_positions', return_value=None), \
                mock.patch.object(scenes, '_enforce_ledger', side_effect=lambda r, *a, **k: r), \
                mock.patch.object(scenes, '_pass2_visual', return_value={'panels': [{'panel_index': 1}]}), \
                mock.patch.object(scenes, 'pass2_frames', return_value=({}, {}, {1: FRAMING[1]})), \
                mock.patch.object(scenes, '_pass3_motion_audio', side_effect=pass3), \
                mock.patch.object(scenes.panel_lint, 'motion_issues', side_effect=lint), \
                mock.patch.object(scenes.annotation, 'annotate', return_value={'conflicts': [], 'notes': []}):
            merged = scenes.generate_scene_4pass({'scene_local_id': 1, 'location': 'Office'}, {}, {}, {}, None,
                                                 {}, '', '')
        self.assertEqual(seen, {'pass3': [[True, False]], 'lint': [[True, False]]})
        self.assertEqual([a['in_frame'] for a in merged['panels'][0]['state']['actors']], [False, True])

    def test_a_silent_reveal_is_noted_and_pass_3_not_asked_again(self):
        """Oldie: every line written to answer that retry was made up ('Теперь он видит магнум.')."""
        def pass3(*args, **kwargs):
            self.assertFalse(kwargs.get('correction'))
            return {'panels': [{'panel_index': 1, 'motion_prompt': '', 'dialogue': ''}]}

        p1 = {'panels': [{'panel_index': 1, 'hook_type': 'revelation'}]}
        with mock.patch.multiple(scenes, _pass1_architecture=mock.Mock(return_value=p1),
                                 _pass1a_state=mock.Mock(return_value={'panels': [P1A['panels'][0]]}),
                                 _pass1b_disposition=mock.Mock(return_value=None), _enforce_positions=mock.Mock(return_value=None),
                                 _enforce_ledger=mock.Mock(side_effect=lambda r, *a, **k: r),
                                 _pass2_visual=mock.Mock(return_value={'panels': [{'panel_index': 1}]}),
                                 pass2_frames=mock.Mock(return_value=({}, {}, {})), _pass3_motion_audio=mock.Mock(side_effect=pass3)), \
                mock.patch.object(scenes.panel_lint, 'motion_issues', return_value=[]), \
                mock.patch.object(scenes.panel_lint.style_limits, 'CAPTIONS', False), \
                mock.patch.object(scenes.annotation, 'annotate', return_value={'conflicts': [], 'notes': []}), \
                self.assertLogs(scenes.logger, 'WARNING') as log:
            scenes.generate_scene_4pass({'scene_local_id': 1, 'location': 'Office', 'panel_count': 1}, {}, {}, {}, None, {}, '', '')
            self.assertEqual(scenes._pass3_motion_audio.call_count, 1)
        self.assertEqual(sum('Pass 3 note' in line and 'revelation' in line for line in log.output), 1)


class UnframedFocusTests(unittest.TestCase):
    def test_a_focus_no_camera_frames_is_an_error_and_keeps_the_scene(self):
        """Prize-v2 S4: one such panel of 32 threw the whole episode away."""
        one = {'panels': [{'panel_index': 1}]}
        conflict = (1, 1, 'Ann', f'{scenes.panel_checks.UNFRAMED_FOCUS} on Nave-View-Primary frames them')
        with mock.patch.multiple(scenes, _pass1_architecture=mock.Mock(return_value=one),
                                 _pass1a_state=mock.Mock(return_value=one), _pass1b_disposition=mock.Mock(return_value=None),
                                 _pass2_visual=mock.Mock(return_value=one), _pass3_motion_audio=mock.Mock(return_value=one),
                                 pass2_frames=mock.Mock(return_value=({}, {}, {}))), \
                mock.patch.object(scenes, '_enforce_lint', side_effect=lambda r, *a, **k: r), \
                mock.patch.object(scenes.annotation, 'annotate', return_value={'conflicts': [conflict], 'notes': []}), \
                self.assertLogs(scenes.logger, 'ERROR') as log:
            done, saved = [], []
            missing = scenes.analyze_scenes_for_episode(
                1, '{"scenes": [{"scene_local_id": 1, "panel_count": 1, "location": "Nave"}]}', {}, {'format': {}},
                None, done, character_info={}, save=saved.append)
        self.assertEqual((missing, len(done[0][1]['scenes']), len(saved)), ([], 1, 1))
        self.assertIn('no camera', log.output[0])


class DistanceRetryTests(unittest.TestCase):
    def test_a_distance_their_spots_deny_is_asked_of_pass_1a_again(self):
        refs = {'Yard-View-Primary': {'type': 'Outdoor', 'anchor_points': {'room_m': [30, 80], 'objects': [], 'zones': [
            {'id': 'near-spot', 'x': 0.5, 'y': 0.1}, {'id': 'far-spot', 'x': 0.5, 'y': 0.9}]}}}
        state = {'actors': [{'name': 'Ann', 'position': 'at near-spot'}, {'name': 'Bob', 'position': 'at far-spot, 1m from Ann'}]}
        p1a = {'panels': [{'panel_index': 1, 'motion_action': '', 'state': state}]}
        with mock.patch.object(scenes, '_pass1_architecture', return_value={'panels': [{'panel_index': 1}]}), \
                mock.patch.object(scenes, '_pass1a_state', side_effect=lambda *a, **k: copy.deepcopy(p1a)) as pass1a, \
                mock.patch.object(scenes, '_pass1b_disposition', side_effect=StopIteration), self.assertRaises(StopIteration):
            scenes.generate_scene_4pass({'scene_local_id': 1, 'location': 'Yard', 'panel_count': 1}, {}, {}, {}, None, refs, '', '')
        self.assertIn('name the spot where they are now', pass1a.call_args_list[1].kwargs['correction'])

    def test_a_partner_at_hand_in_an_ecu_is_asked_out_of_a_portrait_frame_only(self):
        refs = {'Yard-View-Primary': {'type': 'Outdoor', 'anchor_points': {'room_m': [30, 80], 'objects': [], 'zones': [
            {'id': 'spot', 'x': 0.5, 'y': 0.1}, {'id': 'beside', 'x': 0.53, 'y': 0.1}]}}}
        p1a = {'panels': [{'panel_index': 1, 'motion_action': '', 'state': {'must_show': ['Bob'], 'actors': [
            {'name': 'Ann', 'position': 'at [spot]'}, {'name': 'Bob', 'position': 'at [beside]'}]}}]}
        p1 = {'panels': [{'panel_index': 1, 'scale': 'ECU', 'drama_requirements': {'focus_priority': {'primary_target': 'Ann'}}}]}
        for aspect, asked in (('9:16', True), ('16:9', False)):
            with mock.patch.object(scenes, '_pass1_architecture', return_value=copy.deepcopy(p1)), \
                    mock.patch.object(scenes, '_pass1a_state', side_effect=lambda *a, **k: copy.deepcopy(p1a)) as pass1a, \
                    mock.patch.object(scenes, '_pass1b_disposition', side_effect=StopIteration), self.assertRaises(StopIteration):
                scenes.generate_scene_4pass({'scene_local_id': 1, 'location': 'Yard', 'panel_count': 1}, {}, {},
                                            {'image_generation': {'aspect_ratio': aspect}}, None, refs, '', '')
            corrections = ' '.join(c.kwargs['correction'] for c in pass1a.call_args_list[1:])
            self.assertEqual('is in must_show of a ECU' in corrections, asked, aspect)


class CarriedStateTests(unittest.TestCase):
    def test_pass_1a_opens_in_the_last_look_and_is_asked_again_about_a_run_no_clip_holds(self):
        """Unforgiven S2P1, S5P2: pinned again after he broke free; 65 m run in 6 s."""
        refs = {'Yard-View-Primary': {'type': 'Outdoor', 'anchor_points': {'room_m': [30, 80], 'objects': [
            {'id': 'near-rock', 'x': 0.5, 'y': 0.1}, {'id': 'far-rock', 'x': 0.5, 'y': 0.9}], 'zones': []}},
            'Ann': {'type': 'Character', 'variations': ['Ann-Pinned']}, 'Ann-Pinned': {'type': 'Character', 'character_ref': 'Ann'}}
        prev = {'scene': {'panels': [{'panel_index': 1, 'state': {'actors': [
            {'name': 'Ann', 'visual_ref': 'Ann-Pinned', 'motion_action': 'pulls free, into Ann'}]}}]}}
        spec = {'scene_local_id': 2, 'location': 'Yard', 'panel_count': 1, 'entry_state': [{'character': 'Ann', 'visual_ref': 'Ann-Pinned'}]}
        p1a = {'panels': [{'panel_index': 1, 'motion_action': '', 'state': {'actors': [
            {'name': 'Ann', 'position': 'behind [near-rock]', 'motion_action': 'runs to [far-rock]'}]}}]}
        with mock.patch.object(scenes, '_pass1_architecture', return_value={'panels': [{'panel_index': 1, 'duration': 6}]}), \
                mock.patch.object(scenes, '_pass1a_state', side_effect=lambda *a, **k: copy.deepcopy(p1a)) as pass1a, \
                mock.patch.object(scenes, '_pass1b_disposition', side_effect=StopIteration), self.assertRaises(StopIteration):
            scenes.generate_scene_4pass(spec, {}, {}, {}, None, refs, '', '', prev_episode_exit=prev)
        self.assertEqual(pass1a.call_args_list[0].args[0]['entry_state'][0]['visual_ref'], 'Ann')
        self.assertIn('runs 64 m to [far-rock] in 6 s', pass1a.call_args_list[1].kwargs['correction'])


class StubStateTests(unittest.TestCase):
    def test_a_short_state_chain_is_retried_then_loses_the_scene(self):
        """Sevens S6: Pass 1A wrote one empty panel of 13; every later step drew nobody, with no error."""
        p1 = {'panels': [{'panel_index': i} for i in (1, 2)]}
        stub = {'panels': [{'panel_index': 1, 'motion_action': '', 'state': {'actors': []}}]}
        with mock.patch.object(scenes, '_pass1_architecture', return_value=p1), \
                mock.patch.object(scenes, '_pass1a_state', return_value=stub) as pass1a, \
                mock.patch.object(scenes, '_pass2_visual') as pass2, \
                self.assertLogs(scenes.logger, 'ERROR'):
            self.assertIsNone(scenes.generate_scene_4pass({'scene_local_id': 6, 'location': 'Arena', 'panel_count': 2},
                                                          {}, {}, {}, None, {}, '', ''))
        self.assertEqual(pass1a.call_count, 3)
        self.assertIn('write exactly 2', pass1a.call_args.kwargs['correction'])
        pass2.assert_not_called()

    def run_passes(self, drawn, moved):
        """(the scene, Pass 2 calls, Pass 3 calls) of a 2-panel scene whose Pass 2 and 3 answer with these panels."""
        full = {'panels': [{'panel_index': i, 'motion_action': '', 'state': {'actors': []}} for i in (1, 2)]}
        some = lambda n: {'panels': [{'panel_index': i} for i in range(1, n + 1)]}
        with mock.patch.multiple(scenes, _pass1_architecture=mock.Mock(return_value=some(2)),
                                 _pass1a_state=mock.Mock(return_value=full), _pass1b_disposition=mock.Mock(return_value=None),
                                 _pass2_visual=mock.Mock(side_effect=[some(n) for n in drawn]),
                                 _pass3_motion_audio=mock.Mock(side_effect=[some(n) for n in moved]),
                                 pass2_frames=mock.Mock(return_value=({}, {}, {}))), \
                mock.patch.object(scenes.annotation, 'annotate', return_value={'conflicts': [], 'notes': []}):
            scene = scenes.generate_scene_4pass({'scene_local_id': 2, 'location': 'Ledge', 'panel_count': 2},
                                                {}, {}, {}, None, {}, '', '')
            return scene, scenes._pass2_visual.call_count, scenes._pass3_motion_audio.call_count

    def test_a_pass_2_or_3_short_of_panels_is_retried_then_loses_the_scene(self):
        """Unforgiven-v3 E2 S2: Pass 2 drew 2 panels of 10, and the scene was saved with 2."""
        scene, _, _ = self.run_passes([1, 2], [1, 2])
        self.assertEqual(len(scene['panels']), 2)
        self.assertEqual(self.run_passes([1, 1, 1], []), (None, 3, 0))
        self.assertEqual(self.run_passes([2], [1, 1, 1]), (None, 1, 3))


class PackedFallWiringTests(unittest.TestCase):
    def test_pass_1_is_asked_again_for_a_hit_and_its_fall_in_one_panel(self):
        packed = {'panels': [{'panel_index': 1, 'motion_intent': 'Janet fires; he staggers and collapses.'}]}
        with mock.patch.object(scenes, '_pass1_architecture', return_value=packed) as pass1, \
                mock.patch.object(scenes, '_pass1a_state', side_effect=InterruptedError), self.assertRaises(InterruptedError):
            scenes.generate_scene_4pass({'scene_local_id': 1, 'panel_count': 1, 'location': 'Office'}, {}, {}, {}, None,
                                        {}, '', '')
        self.assertIn('both the hit and the fall', str(pass1.call_args))
