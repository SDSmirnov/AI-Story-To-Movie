"""Ledger places behavior."""
import unittest

from lib.studio.continuity import ledger
from lib.studio.screenwriter import enforce


class OneWordAnchorTests(unittest.TestCase):
    def test_a_one_word_anchor_is_where_pass_1a_puts_them(self):
        """S7: Pass 1A sat Janet in [armchair]; '[armchair]' read as no anchor, so carrying her over from S6's
        [kitchenette-doorway] cost nothing and she sat on air at the doorway through P1-P5."""
        from lib.studio.continuity import ledger
        panel = {'state': {'actors': [{'name': 'Janet', 'position': 'seated in [armchair] near the far corner'}]}}
        self.assertEqual(ledger.places(panel)['Janet'].anchor, 'armchair')
        self.assertEqual(ledger.ANCHOR.findall('on [couch] toward [couch-side-table], at [P1]'), ['couch', 'couch-side-table'])


class BareSpotTests(unittest.TestCase):
    """Unforgiven S3: 'at rear-rock-slump-spot, against [rear-rock]' was read as at the rock: 59 false warnings."""
    ANCHORS = {'room_m': [18, 8], 'objects': [{'id': 'rear-rock', 'x': 0.5, 'y': 0.1}, {'id': 'ledge', 'x': 0.5, 'y': 0.9},
                                             {'id': 'boulder-row', 'x': 0.8, 'y': 0.9}],
               'zones': [{'id': 'slump-spot', 'x': 0.5, 'y': 0.3}, {'id': 'gap-center', 'x': 0.5, 'y': 0.8}]}
    REFS = {'Ledge-View-Primary': {'type': 'Outdoor', 'anchor_points': ANCHORS}}

    def panel(self, index, position, motion='', look='Ned', name='Ned', place='Ledge', **actor):
        return {'panel_index': index, 'state': {'place': place, 'actors': [
            {'name': name, 'position': position, 'motion_action': motion, 'visual_ref': look, **actor}]}}

    def test_a_spot_is_named_with_or_without_brackets_a_plain_word_is_none(self):
        self.assertEqual(ledger.spots_named('at slump-spot, against [rear-rock] by the ledge', self.ANCHORS), ['slump-spot', 'rear-rock'])
        self.assertEqual(ledger.spots_named('at slump-spot, against [rear-rock]', None), ['rear-rock'])

    def test_what_they_face_or_measure_from_is_not_where_they_are(self):
        self.assertEqual(ledger.own_spots('2m toward [ledge] from Munny at gap-center, seated at [slump-spot]', self.ANCHORS),
                         ['slump-spot'])

    def test_the_contract_accepts_a_bare_spot_and_a_move_performed_in_the_last_panel(self):
        spec = {'location': 'Ledge', 'exit_state': [{'character': 'Ned', 'place': 'slump-spot'}]}
        found = lambda *a: ledger.declared_issues([self.panel(1, *a)], spec, self.REFS.get)
        self.assertEqual(found('at slump-spot, against [rear-rock]'), [])
        self.assertEqual(found('at gap-center', 'walks from gap-center to slump-spot and sits'), [])
        self.assertEqual(len(found('at gap-center', 'walks to [boulder-row]')), 1)
        self.assertEqual(len(found('at gap-center', 'shifts his weight, pulls the trigger')), 1)

    def test_a_cut_accepts_the_move_its_last_panel_performs(self):
        now, spec = self.panel(1, 'at slump-spot'), {'location': 'Ledge'}
        found = lambda motion: ledger.boundary_issues(self.panel(9, 'at gap-center', motion), spec, now, spec, lookup=self.REFS.get)
        self.assertEqual(found('sits back to slump-spot'), [])
        self.assertEqual(len(found('shifts his weight and aims')), 1)

    def test_every_verb_the_prompt_asks_for_is_read_as_a_move(self):
        from lib.core.prompts import MOVES
        for verb in (*MOVES, 'leap', 'stride'):
            third = verb + ('es' if verb.endswith('ch') else 's')
            self.assertTrue(ledger._MOVE.search(f'{third} to [ledge]'), third)
        self.assertFalse(ledger._MOVE.search('wipes his face, understanding'))


class ReturnTests(unittest.TestCase):
    """Unforgiven S3-S5: a crosscut left the canyon, came back in the next scene, and three cowboys stood 67 m off."""
    REFS = {**BareSpotTests.REFS, 'Canyon-View-Primary': {'type': 'Outdoor', 'anchor_points': {
        'room_m': [30, 80], 'zones': [{'id': 'far-rocks', 'x': 0.5, 'y': 0.9}, {'id': 'near-rocks', 'x': 0.5, 'y': 0.1}]}}}
    panel = BareSpotTests.panel
    SPEC = {'location': 'Ledge', 'environment': {'kind': 'crosscut', 'places': ['Ledge', 'Canyon']}}

    def found(self, start, motion='aims', before='Slim', now='Slim', cut=False, **spec):
        slim = lambda i, spot, motion, look: self.panel(i, f'at {spot}', motion, look, 'Slim', 'Canyon')
        prev = {**self.SPEC, 'panels': [slim(1, 'far-rocks', motion, before), self.panel(2, 'at gap-center')]}
        panels = [self.panel(1, 'at gap-center'), slim(2, start, '', now)]
        panels[1]['state']['time_cut'] = cut
        return [i.message for i in ledger.return_issues(prev, panels, {**self.SPEC, **spec}, self.REFS.get)]

    def test_the_look_their_last_action_left_crosses_the_cut(self):
        """Unforgiven S1P11 freed Davey, 'into Davey'; S2 opened him pinned again and no check saw it."""
        freed = lambda now: self.found('far-rocks', 'pulls his leg clear, into Slim', 'Slim-Pinned', now)
        self.assertEqual(freed('Slim-Pinned'), ['wardrobe Slim → Slim-Pinned across a continuous cut'])
        self.assertEqual(freed('Slim'), [])
        self.assertEqual(self.found('far-rocks', 'aims', 'Slim-Pinned', 'Slim-Pinned'), [])

    def test_people_are_where_their_last_panel_there_left_them(self):
        self.assertEqual(self.found('far-rocks'), [])
        self.assertEqual(self.found('near-rocks'), ['moves [far-rocks] → [near-rocks], about 64 m across a continuous cut'])
        self.assertEqual(self.found('near-rocks', 'runs to near-rocks'), [])
        self.assertEqual(self.found('near-rocks', transition_in='time_skip'), [])
        self.assertEqual(self.found('near-rocks', cut=True), [])

    def test_both_passes_ask_for_it(self):
        slim = lambda i, spot: self.panel(i, f'at {spot}', 'aims', 'Slim', 'Slim', 'Canyon')
        last = self.panel(2, 'at gap-center')
        prev = {'panel': last, 'scene': {**self.SPEC, 'panels': [slim(1, 'far-rocks'), last]}}
        p1a = {'panels': [self.panel(1, 'at gap-center'), slim(2, 'near-rocks')]}
        place = lambda i, name, anchor: {'panel_index': i, 'placements': [{'character': name, 'anchor': anchor, 'relation': 'at'}]}
        p1b = {'panels': [place(1, 'Ned', 'gap-center'), place(2, 'Slim', 'near-rocks')]}
        for found in (enforce._ledger_issues(p1a, self.SPEC, prev, set(), self.REFS.get),
                      enforce._position_issues(p1a, p1b, self.SPEC, self.REFS, '9:16', prev)):
            self.assertIn('across a continuous cut', ' | '.join(i.message for i in found if i.character == 'Slim'))

    def test_and_in_the_look_it_left_them_in(self):
        self.assertEqual(self.found('far-rocks', now='Slim-Bloodied'), ['wardrobe Slim → Slim-Bloodied across a continuous cut'])
        self.assertEqual(self.found('far-rocks', 'falls, shot, into Slim-Bloodied', now='Slim-Bloodied'), [])

    def test_the_plan_keeps_a_look_across_a_continuous_cut(self):
        def play(look, **scene):
            state = lambda v: [{'character': 'Slim', 'place': 'far-rocks', 'visual_ref': v}]
            return {'episodes': [{'episode_id': 1, 'scenes': [
                {'scene_local_id': 1, 'location': 'Canyon', 'exit_state': state('Slim')},
                {'scene_local_id': 2, 'location': 'Canyon', 'transition_in': 'continuous', 'entry_state': state(look), **scene}]}]}
        self.assertEqual(ledger.screenplay_issues(play('Slim')), [])
        self.assertIn('visual_ref Slim → Slim-Bloodied', str(ledger.screenplay_issues(play('Slim-Bloodied'))[0]))
        self.assertEqual(ledger.screenplay_issues(play('Slim-Bloodied', transition_in='time_skip')), [])


class TravelTests(unittest.TestCase):
    """Unforgiven-v3 S2: Davey crawled toward the boulders in P8 and lay beside the pony again in P10."""
    YARD = {'Yard-View-Primary': {'type': 'Outdoor', 'anchor_points': {'room_m': [40, 100], 'objects': [
        {'id': 'far-rocks', 'x': 0.5, 'y': 0.75}, {'id': 'near-post', 'x': 0.5, 'y': 0.59}],
        'zones': [{'id': 'floor-center', 'x': 0.5, 'y': 0.57}, {'id': 'gate-zone', 'x': 0.5, 'y': 0.4}]}}}

    def said(self, motion, then):
        panels = [{'panel_index': i, 'location_references': ['Yard-View-Primary'], 'state': {'actors': [
            {'name': 'Davey', 'position': position, 'motion_action': action}]}}
            for i, position, action in ((8, 'at [floor-center]', motion), (10, then, 'lies still'))]
        return [i.message for i in ledger.panel_issues(panels, {'scene_id': 2, 'location': 'Yard-View-Primary'}, self.YARD.get)]

    def test_whoever_travels_toward_a_far_spot_opens_the_next_panel_nearer(self):
        crawl = 'crawls across the dust, pulls himself onward toward far-rocks'
        [message] = self.said(crawl, 'at [floor-center], on hands and knees')
        self.assertIn('goes toward [far-rocks]', message)
        for then in ('at [floor-center], 5 m in front of [far-rocks]', 'at [far-rocks]'):
            self.assertEqual(self.said(crawl, then), [])

    def test_whoever_opens_the_next_panel_farther_off_is_no_nearer_either(self):
        found = self.said('crawls toward [far-rocks]', 'at [gate-zone]')
        self.assertTrue(any('no nearer' in m for m in found), found)

    def test_a_run_is_measured_in_metres_where_both_ends_have_them(self):
        def said(then, y_m):
            panels = [{'panel_index': i, 'location_references': ['Yard-View-Primary'], 'state': {'actors': [
                {'name': 'Davey', 'position': position, 'motion_action': action, 'pos': {'x_m': 20, 'y_m': y, 'anchor': 'floor-center'}}]}}
                for i, position, action, y in ((8, 'at [floor-center]', 'runs toward the bend', 57), (10, then, 'lies still', y_m))]
            return [i.message for i in ledger.panel_issues(panels, {'scene_id': 2, 'location': 'Yard-View-Primary'}, self.YARD.get)
                    if i.message.startswith('runs in panel')]
        self.assertEqual(len(said('mid-field, by [floor-center]', 57)), 1)  # other words, the same metres
        self.assertEqual(said('at [floor-center]', 71), [])

    def test_whoever_runs_toward_no_anchor_opens_the_next_panel_somewhere_else(self):
        """Dopusk S6: three ninjas ran 'toward the gravel bend' for six panels, 7 m from it in each."""
        [message] = self.said('runs forward across the field toward the bend', 'at [floor-center]')
        self.assertTrue(message.startswith('runs in panel'), message)
        for motion, then in (('runs across the field toward the bend', 'at [gate-zone]'),
                             ('runs his hand toward the holster', 'at [floor-center]'),
                             ('tracks Jim as he runs toward the bend', 'at [floor-center]'),
                             ('turns toward the bend', 'at [floor-center]'),
                             ('runs toward [near-post]', 'at [floor-center]')):  # an anchor is `_stuck`'s to measure
            self.assertFalse([m for m in self.said(motion, then) if m.startswith('runs in panel')], motion)

    def test_a_turn_a_near_spot_or_someone_elses_run_is_no_travel(self):
        for motion in ('turns toward [far-rocks]', 'crawls to [near-post]', 'tracks Jim as he runs toward [far-rocks]',
                       "steps along Jim's crawl toward [far-rocks]", 'crawls a yard, aims toward [far-rocks]'):
            self.assertEqual(self.said(motion, 'at [floor-center]'), [], motion)


class OffScreenWalkTests(unittest.TestCase):
    """Jack at the yard doors in P1, three panels of Jane, Jack at the front door 15 m away in P5."""
    REFS = {f'{area}-View-Primary': {'type': 'Outdoor', 'anchor_points': {'room_m': [20, 100], 'zones': [], 'objects': [
        {'id': 'yard-doors', 'x': 0.5, 'y': 0.0}, {'id': 'front-door', 'x': 0.5, 'y': 0.15}, {'id': 'far-gate', 'x': 0.5, 'y': 0.5}]}}
        for area in ('Yard', 'Porch')}
    SCENE = {'scene_id': 1, 'location': 'Yard-View-Primary'}

    def panel(self, index, seconds, name, spot, pose='standing', motion='nods'):
        return {'panel_index': index, 'duration': seconds, 'state': {'place': 'Yard', 'actors': [
            {'name': name, 'position': f'at [{spot}]', 'pose': pose, 'motion_action': motion}]}}

    def panels(self, seconds, to='front-door', pose='standing'):
        return [self.panel(1, 5, 'Jack', 'yard-doors', pose), *(self.panel(i, s, 'Jane', 'front-door') for i, s in enumerate(seconds, 2)),
                self.panel(5, 4, 'Jack', to)]

    def test_panels_without_him_give_him_time_to_walk(self):
        for scene in (self.SCENE, {**self.SCENE, 'environment': {'kind': 'crosscut', 'places': ['Yard', 'Porch']}}):
            self.assertEqual(ledger.panel_issues(self.panels((6, 5, 4)), scene, self.REFS.get), [])
            [issue] = ledger.panel_issues(self.panels((1, 1, 1)), scene, self.REFS.get)
            self.assertIn('about 15 m', issue.message)

    def test_a_step_or_a_crouch_is_no_walk_across_the_yard(self):
        for motion, found in (('steps 1 m toward Jane and crouches', 1), ('shifts his weight', 1), ('walks off', 0),
                              ('steps to [front-door]', 0)):
            cut = [self.panel(1, 5, 'Jack', 'yard-doors', motion=motion), self.panel(2, 4, 'Jack', 'front-door')]
            self.assertEqual(len(ledger.panel_issues(cut, self.SCENE, self.REFS.get)), found, motion)

    def test_a_step_before_he_goes_unseen_still_leaves_him_time_to_walk(self):
        jack, *rest = self.panels((6, 5, 4))
        jack['state']['actors'][0]['motion_action'] = 'steps back and crouches'
        self.assertEqual(ledger.panel_issues([jack, *rest], self.SCENE, self.REFS.get), [])

    def test_a_cut_in_time_while_he_is_away_owes_no_move(self):
        panels = self.panels((1, 1, 1))
        panels[2]['state']['time_cut'] = True
        self.assertEqual(ledger.panel_issues(panels, self.SCENE, self.REFS.get), [])

    def test_no_walk_for_a_man_lying_nor_across_the_whole_yard(self):
        for panels in (self.panels((6, 5, 4), pose='lying on his back'), self.panels((30, 30, 30), to='far-gate')):
            self.assertEqual(len(ledger.panel_issues(panels, self.SCENE, self.REFS.get)), 1)

    def test_the_next_scene_counts_the_panels_on_both_sides_of_the_cut(self):
        for seconds, found in (((6, 5, 4), 0), ((1, 1, 1), 1)):
            *before, last, jack = self.panels(seconds)
            self.assertEqual(len(ledger.return_issues({**self.SCENE, 'panels': before}, [last, jack], self.SCENE, self.REFS.get)), found)


class SameObjectTests(unittest.TestCase):
    """Unforgiven-v3: '0.3 m behind [rocks]' then 'at [rocks-zone], behind [rocks]' was a move, the rocks' centre 2.7 m off."""
    REFS = {'Canyon-View-Primary': {'type': 'Outdoor', 'anchor_points': {'room_m': [40, 100], 'objects': [
        {'id': 'cow-rocks', 'x': 0.25, 'y': 0.05, 'width_x': 0.125, 'depth_y': 0.03}, {'id': 'far-wall', 'x': 0.5, 'y': 0.95, 'width_x': 1.0},
        {'id': 'big-boulders', 'x': 0.55, 'y': 0.72, 'width_x': 0.15, 'depth_y': 0.03}],
        'zones': [{'id': 'rocks-zone', 'x': 0.25, 'y': 0.077}, {'id': 'floor-center', 'x': 0.55, 'y': 0.57}]}}}

    def moves(self, was, now, pos=None):
        def panel(position, **actor):
            return {'panel_index': 1, 'state': {'place': 'Canyon', 'actors': [{'name': 'Slim', 'position': position, **actor}]}}
        return [i.message for i in ledger.boundary_issues(panel(was, **({'pos': pos} if pos else {})), {}, panel(now),
                                                          {'scene_id': 2, 'location': 'Canyon'}, lookup=self.REFS.get)]

    def test_both_right_at_one_object_are_one_place(self):
        self.assertEqual(self.moves('0.3 m behind [cow-rocks]', 'at [rocks-zone], behind [cow-rocks]'), [])
        self.assertEqual(self.moves('0.3 m behind [cow-rocks]', 'at [rocks-zone]', {'x_m': 10, 'y_m': 6.8, 'anchor': 'cow-rocks'}), [])

    def test_a_distance_counts_from_a_one_word_id_too(self):
        self.assertEqual(ledger._right_at('at [rocks-zone], 0.5 m behind [couch]', None), {'rocks-zone', 'couch'})
        self.assertEqual(ledger._right_at('at [rocks-zone], 5 m behind [couch]', None), set())

    def test_a_stated_distance_or_a_long_wall_is_no_one_place(self):
        slid = self.moves('at [floor-center], 4 m in front of [big-boulders]', 'at [floor-center], 12 m in front of [big-boulders]',
                          {'x_m': 22, 'y_m': 66.5, 'anchor': 'big-boulders'})
        self.assertEqual(slid, ['moves [big-boulders] → [floor-center], about 10 m across a continuous cut'])
        self.assertEqual(len(self.moves('at [cow-rocks], by [far-wall]', 'at [floor-center], by [far-wall]')), 1)
