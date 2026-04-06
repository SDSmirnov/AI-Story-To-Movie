"""Enforce continuity behavior."""
import unittest
from lib.studio.continuity.ledger import Issue
from lib.studio.screenwriter.enforce import _carry_over, _keep_looks, carry_looks, run_issues, show_issues


class ContinuityTests(unittest.TestCase):
    def test_a_move_across_a_continuous_cut_keeps_the_previous_placement_while_it_lasts(self):
        """S2P1: the Groom and Evelin slid 1.1 m toward the Bride through two Pass 1B answers."""
        prev = {'state': {'actors': [{'name': 'Evelin', 'placement': {
            'anchor': 'carpet-center', 'relation': 'in-front-of', 'target': '', 'distance_m': 1.1,
            'posture': 'standing'}}]}}
        at_centre = {'character': 'Evelin', 'anchor': 'carpet-center', 'relation': 'at', 'target': '',
                     'distance_m': 0, 'posture': 'standing'}
        p1b = {'panels': [{'panel_index': i, 'placements': [dict(at_centre, **extra)]}
                          for i, extra in ((1, {}), (2, {}), (3, {'anchor': 'mirror-front'}), (4, {}))]}
        carried = _carry_over(p1b, [Issue(2, 1, 'Evelin', 'moves 1.1 m across a continuous cut')], {'panel': prev}, {})
        spots = [(p['placements'][0]['anchor'], p['placements'][0]['relation']) for p in carried['panels']]
        self.assertEqual(spots, [('carpet-center', 'in-front-of')] * 2 + [('mirror-front', 'at'), ('carpet-center', 'at')])
        self.assertEqual(p1b['panels'][0]['placements'][0]['relation'], 'at')  # the original is untouched
        self.assertIsNone(_carry_over(p1b, [Issue(2, 1, 'Evelin', 'placement off')], {'panel': prev}, {}))


class EntryLookTests(unittest.TestCase):
    """Unforgiven S1: P11 freed Davey, but the plan kept him pinned at the end of S1 and the start of S2."""
    def entered(self, exit_look, motion='', **spec):
        prev = {'scene': {'panels': [{'panel_index': 1, 'state': {'actors': [
            {'name': 'Davey', 'visual_ref': 'Davey-Pinned', 'motion_action': motion}]}}, {'panel_index': 2, 'state': {'actors': [{'name': 'Ned'}]}}]}}
        scene = {'entry_state': [{'character': 'Davey', 'visual_ref': 'Davey-Pinned'}, {'character': 'Ned', 'visual_ref': 'Ned'}],
                 'exit_state': [{'character': 'Davey', 'visual_ref': exit_look}], **spec}
        carry_looks(scene, prev)
        return [scene[k][0]['visual_ref'] for k in ('entry_state', 'exit_state')]

    def test_a_scene_enters_in_the_look_the_panels_left(self):
        self.assertEqual(self.entered('Davey-Shot', 'pulls free, into Davey'), ['Davey', 'Davey-Shot'])

    def test_an_exit_that_repeats_the_guess_follows(self):
        self.assertEqual(self.entered('Davey-Pinned', 'pulls free, into Davey'), ['Davey', 'Davey'])

    def test_an_unchanged_look_and_a_skip_in_time_keep_the_plans(self):
        self.assertEqual(self.entered('Davey', 'claws the dust'), ['Davey-Pinned', 'Davey'])
        self.assertEqual(self.entered('Davey', 'pulls free, into Davey', transition_in='time_skip'), ['Davey-Pinned', 'Davey'])

    def test_a_first_scene_has_none_to_carry(self):
        scene = {'entry_state': [{'character': 'Davey', 'visual_ref': 'Davey'}]}
        carry_looks(scene, None)
        self.assertEqual(scene['entry_state'][0]['visual_ref'], 'Davey')


class RunTests(unittest.TestCase):
    """Unforgiven S5P2: Slim ran 65 m to the boulders in a 6 s clip; only a log note said so, after the panels."""
    REFS = {'Yard-View-Primary': {'type': 'Outdoor', 'anchor_points': {'room_m': [40, 100], 'objects': [
        {'id': 'near-rocks', 'x': 0.5, 'y': 0.05}, {'id': 'big-boulders', 'x': 0.5, 'y': 0.7}], 'zones': []}}}

    def issues(self, motion='runs to [big-boulders]', seconds=6, name='Slim', position='behind [near-rocks]'):
        p1a = {'panels': [{'panel_index': 2, 'duration': seconds, 'state': {'place': 'Yard', 'actors': [
            {'name': name, 'position': position, 'motion_action': motion}]}}]}
        return [i.message for i in run_issues(p1a, {'scene_local_id': 5, 'location': 'Yard'}, self.REFS.get)]

    def test_a_run_no_clip_holds_is_an_issue(self):
        self.assertTrue(self.issues()[0].startswith('runs 65 m to [big-boulders] in 6 s, 48 m at most'))

    def test_a_longer_clip_a_start_on_the_way_and_a_run_out_pass(self):
        self.assertEqual(self.issues(seconds=10), [])
        self.assertEqual(self.issues(position='30 m in front of [big-boulders]'), [])
        self.assertEqual(self.issues('breaks into a run out onto the open floor'), [])

    def test_a_horse_and_its_rider_are_no_runners(self):
        self.assertEqual(self.issues(name='Horse'), [])
        self.assertEqual(self.issues(position="in the saddle of Paint, behind [near-rocks]"), [])


class KeptLookTests(unittest.TestCase):
    """Dopusk S2P9, S3P5: a look changed between two panels with nothing in the action to change it."""
    def looks(self, *panels, issue=(2, 'Jo', 'wardrobe Jo-Beaten → Jo with no change in the action: keep Jo-Beaten')):
        p1a = {'panels': [{'panel_index': i, 'state': {'actors': [{'name': 'Jo', 'visual_ref': look, 'motion_action': motion}]}}
                          for i, (look, motion) in enumerate(panels, 1)]}
        kept = _keep_looks(p1a, [Issue(1, *issue)])
        return [p['state']['actors'][0]['visual_ref'] for p in kept['panels']]

    def test_the_look_before_stays_until_it_changes_again(self):
        self.assertEqual(self.looks(('Jo-Beaten', ''), ('Jo', ''), ('Jo', ''), ('Jo-Wet', '')),
                         ['Jo-Beaten', 'Jo-Beaten', 'Jo-Beaten', 'Jo-Wet'])

    def test_an_action_that_changes_the_look_ends_it(self):
        self.assertEqual(self.looks(('Jo-Beaten', ''), ('Jo', 'falls in the river, into Jo-Wet'), ('Jo', '')),
                         ['Jo-Beaten', 'Jo-Beaten', 'Jo'])

    def test_other_issues_leave_the_looks(self):
        self.assertEqual(self.looks(('Jo-Beaten', ''), ('Jo', ''), issue=(2, 'Jo', 'moves 5 m with no move')), ['Jo-Beaten', 'Jo'])


class ShowTests(unittest.TestCase):
    """Dopusk S9P2: a close-up on a standing man had to show the one seated 2 m away."""
    REFS = {'Yard-View-Primary': {'type': 'Outdoor', 'anchor_points': {'room_m': [40, 100], 'objects': [], 'zones': [
        {'id': 'spot', 'x': 0.5, 'y': 0.5}, {'id': 'near', 'x': 0.525, 'y': 0.5}, {'id': 'far', 'x': 0.6, 'y': 0.5}]}}}

    def issues(self, scale='CU', at='far', style='Single', aspect='9:16'):
        p1 = {'panels': [{'panel_index': 1, 'scale': scale, 'drama_requirements': {
            'shot_scale': scale, 'composition_style': style, 'focus_priority': {'primary_target': 'Bob'}}}]}
        p1a = {'panels': [{'panel_index': 1, 'state': {'place': 'Yard', 'must_show': ['Ann'], 'actors': [
            {'name': 'Bob', 'position': 'at [spot]'}, {'name': 'Ann', 'position': f'at [{at}]'}]}}]}
        return [i.character for i in show_issues(p1a, p1, {'scene_local_id': 9, 'location': 'Yard'}, self.REFS.get, aspect)]

    def test_a_close_shot_holds_nobody_far_from_its_focus(self):
        self.assertEqual(self.issues(), ['Ann'])
        self.assertEqual(self.issues(at='near'), [])
        self.assertEqual(self.issues('MS'), [])

    def test_an_extreme_close_up_holds_its_focus_alone_unless_the_frame_is_wide(self):
        for aspect, at, found in (('9:16', 'near', ['Ann']), ('3:4', 'near', ['Ann']), ('16:9', 'near', []), ('16:9', 'far', ['Ann'])):
            self.assertEqual(self.issues('ECU', at=at, aspect=aspect), found, (aspect, at))

    def acting(self, motion, scale='MS', secondary='', seat='none', **state):
        p1 = {'panels': [{'panel_index': 1, 'scale': scale, 'drama_requirements': {
            'shot_scale': scale, 'focus_priority': {'primary_target': 'Bob', 'secondary_target': secondary}}}]}
        p1a = {'panels': [{'panel_index': 1, 'motion_action': motion, 'state': {'place': 'Yard', 'must_show': [], 'actors': [
            {'name': 'Bob', 'position': 'at [spot]'}, {'name': 'Ann', 'position': 'at [far]', 'vehicle_position': seat}], **state}}]}
        return [i.character for i in show_issues(p1a, p1, {'scene_local_id': 9, 'location': 'Yard'}, self.REFS.get)]

    def test_whoever_the_action_moves_in_a_wide_enough_shot_is_asked_for(self):
        for scale in ('MS', 'WS'):
            for motion in ('Bob nods; Ann turns to the punch', 'Bob and Ann run', 'Bob nods. Kid, Bob, and Ann run'):
                self.assertEqual(self.acting(motion, scale), ['Ann'], (motion, scale))
        for motion, kw in (('Bob nods; Ann turns', {'must_show': ['Ann']}), ('Bob nods; Ann turns', {'secondary': 'Ann'}),
                           ('Bob nods; Ann turns', {'must_hide': ['Ann']}), ('Bob nods; Ann turns', {'scale': 'MCU'}),
                           ('Bob nods; Ann turns', {'seat': 'driver'}), ('Bob turns to Ann', {}), ("Ann's hat falls; Bob nods", {}), ('Bob nods and Ann turns', {'must_show': ['Ann']}),
                           ('Ann comes in', {'actors': [{'name': 'Bob'}, {'name': 'Ann', 'position': 'outside the yard, off-stage'}]}),
                           ('Bob nods; [spot] shakes', {'actors': [{'name': 'Bob'}, {'name': ''}]})):
            self.assertEqual(self.acting(motion, **kw), [], (motion, kw))

    def test_an_over_the_shoulder_partner_is_its_foreground(self):
        self.assertEqual(self.issues(style='Over-the-shoulder'), [])
