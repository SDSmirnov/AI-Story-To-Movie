"""Plan lint: shared shots, looks, cars and prompt rules."""
import unittest
from lib.core.prompts import _substitute
from lib.studio.geometry.blocking.panel_props import resting_props
from lib.studio.screenwriter import cast, episodes
from lib.studio.qa import plan_lint
from lib.studio.screenwriter.enforce import canonical_panel_refs, canonical_refs


def scene(panels, count=None, sid=1):
    blocks = '\n'.join(f"P{i} [dialogue_exchange | MS | Room]:\nACTION: x\nDIALOGUE SEED: {seed}"
                       for i, seed in enumerate(panels, 1))
    return {'scene_local_id': sid, 'panel_count': count or len(panels), 'scene_instructions': blocks}


REFS = {'Karlos': {'type': 'Character'}, 'English-Girl': {'type': 'Character'},
        'Unnamed-Tourist': {'type': 'Character'},
        'Cadillac-Exterior': {'type': 'Vehicle'}, 'Cadillac-Interior-From-Entrance': {'type': 'Vehicle'},
        'Annex-Driveway-View-Primary': {'type': 'Outdoor'}}


class LooseShotTests(unittest.TestCase):
    """Sevens.07: a page a panel's worth of entrances, walks and looks (prompts.PANEL_IS_SHOT)."""

    def _issues(self, *panels: tuple, counts=range(2, 13)) -> list[int]:
        blocks = '\n'.join(f"P{i} [{hook} | MS | {place}]:\nACTION: x\nDIALOGUE SEED: {seed}"
                           for i, (hook, place, seed) in enumerate(panels, 1))
        plan = {'episodes': [{'episode_id': 1, 'scenes': [{'scene_local_id': 1, 'scene_instructions': blocks}]}]}
        return [i.panel_index for i in plan_lint.loose_issues(plan, list(counts))]

    QUIET, THOUGHT, LINE = '— silence —', 'VO: It was his turn.', 'Frelaine: “Hello.”'

    def test_an_entrance_a_look_and_a_thought_are_one_shot(self):
        way_in = [('scene_open', 'Shop', self.QUIET), ('narrative', 'Shop', self.QUIET), ('emotional_beat', 'Shop', self.THOUGHT)]
        self.assertEqual(self._issues(*way_in, ('dialogue_exchange', 'Shop', self.LINE)), [1])
        self.assertEqual(self._issues(*way_in, *way_in), [1, 4])

    def test_small_talk_is_one_shot(self):
        names = [('dialogue_exchange', 'Cafe', x) for x in ('Frelaine: “Janet what?”', 'Janet: “Janet Patzig.”')]
        self.assertEqual(self._issues(*names, ('revelation', 'Cafe', self.LINE)), [1])

    def test_shots_of_their_own_are_left_alone(self):
        for name, pair in {'peak': [('scene_open', 'Room', self.QUIET), ('impact', 'Room', self.QUIET)],
                           'blows': [('action', 'Room', self.QUIET)] * 2,
                           'places': [('narrative', 'Taxi', self.QUIET), ('narrative', 'Street', self.QUIET)],
                           'lines': [('dialogue_exchange', 'Room', 'Janet: “You can’t hide from a Hunter, not a good one.”')] * 2,
                           'turns': [('dialogue_exchange', 'Room', ' / '.join([self.LINE, 'Janet: “Hello.”'] * 2)), ('dialogue_exchange', 'Room', self.LINE)],
                           'long': [('narrative', 'Room', 'VO: ' + 'word ' * 30)] * 2}.items():
            with self.subTest(name):
                self.assertEqual(self._issues(*pair, ('impact', 'Room', self.QUIET)), [])

    def test_a_meal_or_a_film_told_in_a_line_is_one_panel(self):
        """Sevens.07 S9: 'went to a movie' took two panels, the least a scene could have (prompts.PACE)."""
        film = [('scene_open', 'Movie-Theater', self.QUIET), ('scene_close', 'Movie-Theater', self.QUIET)]
        self.assertEqual(self._issues(*film), [])
        self.assertEqual(self._issues(*film, counts=range(1, 13)), [1])

    def test_a_scene_that_may_not_have_fewer_panels_is_left_alone(self):
        walk = [('narrative', 'Room', self.QUIET)] * 2
        self.assertEqual(self._issues(*walk, counts=[2, 4]), [])
        self.assertEqual(self._issues(*walk, *[('impact', 'Room', self.QUIET)] * 2, counts=[2, 4]), [])  # three has no layout

    def test_an_episode_that_plays_an_earlier_one_again_is_dropped(self):
        source = '“You haven’t asked if I love you.”\n\n“What?”\n\n“Don’t kid around.”'
        asked, what, kid = ('Janet: “You haven’t asked if I love you.”', 'Frelaine: “What?”', 'Frelaine: “Don’t kid around.”')

        def kept(*episodes: list) -> list[int]:
            plan = {'episodes': [{'episode_id': i, 'scenes': [scene(seeds)]} for i, seeds in enumerate(episodes, 7)]}
            return [e['episode_id'] for e in plan_lint.without_replays(plan, source)['episodes']]
        self.assertEqual(kept([asked, what, kid], [asked, what]), [7])
        self.assertEqual(kept([asked, what], [asked, kid]), [7, 8])  # it goes on
        self.assertEqual(kept([asked, what], [self.QUIET], [what]), [7, 8, 9])  # a silent one, a common word


class ForeignEpisodeTests(unittest.TestCase):
    """Hitchhiker: the plan's last episode staged the next chapter from the spirit guide's summary of the whole book."""
    HERE = 'The cop came slowly up to my open window. “What is the hurry today, sir?” he said to me.'
    ELSEWHERE = 'He holds up the brown leather belt and grins. “Have you ever seen this thing before?”'

    def foreign(self, *episodes):
        plan = {'episodes': [{'episode_id': i, 'raw_narrative': raw, 'scenes': [scene([seed])]}
                             for i, (raw, seed) in enumerate(episodes, 1)]}
        return [e['episode_id'] for e in plan_lint.without_foreign(plan, self.HERE)['episodes']]

    def test_an_episode_of_another_chapter_is_dropped(self):
        own = (self.HERE, 'Cop: “What is the hurry today, sir?”')
        self.assertEqual(self.foreign(own, (self.ELSEWHERE, 'Fish: “Have you ever seen this thing before?”')), [1])
        self.assertEqual(self.foreign(own, (self.ELSEWHERE, 'Cop: “What is the hurry today, sir?”')), [1, 2])
        self.assertEqual(self.foreign(own, ('He nods.', '— silence —')), [1, 2])  # nothing to tell by

    def test_a_plan_that_copies_nothing_is_not_judged(self):
        self.assertEqual(self.foreign((self.ELSEWHERE, 'Fish: “Have you ever seen this thing before?”')), [1])


class SharedShotTests(unittest.TestCase):
    """Sevens S4 after one shot took a quick exchange (prompts.PANEL_IS_SHOT): a shared seed names its speakers, a
    person a panel shows is in the scene, a thought in plain narration is a beat."""
    FRELAINE = {'character': 'Stanton-Frelaine', 'place': 'Cab', 'visual_ref': 'Stanton-Frelaine'}
    DRIVER = {'character': 'Cab-Driver', 'place': 'Cab', 'visual_ref': ''}
    JANET = {'character': 'Janet-Marie-Patzig', 'place': 'zone-table', 'visual_ref': 'Janet-Marie-Patzig'}

    def _plan(self, action: str, entry: list, *more: dict) -> dict:
        cab = {'scene_local_id': 1, 'panel_count': 1, 'entry_state': entry, 'exit_state': entry,
               'scene_instructions': f"P1 [engage | CU | Cab]:\nACTION: {action}\nDIALOGUE SEED: — silence —"}
        return {'episodes': [{'episode_id': 4, 'scenes': [cab, *more]}]}

    def test_a_shared_seed_names_each_speaker(self):  # S4.2 P9: one speech in two parts read as two voices
        bare = scene(['“I am a bad, bad girl.” / “So I signed for ECB.”'])
        named = scene(['Frelaine: “Janet what?” / Janet: “Janet Patzig.”', '“Hello.” / — silence —', '“Sure.”'])
        self.assertEqual(len(plan_lint.speaker_issues({'episodes': [{'episode_id': 4, 'scenes': [bare]}]})), 1)
        self.assertEqual(plan_lint.speaker_issues({'episodes': [{'episode_id': 4, 'scenes': [named]}]}), [])

    def test_a_person_seen_from_a_scene_is_in_it(self):  # S4.1 P2: Janet through the window of a Cab-only scene
        cafe = {'scene_local_id': 2, 'entry_state': [self.JANET], 'scene_instructions': ''}
        seen = self._plan("Through the window, Janet's hands lie flat on the table. A waiter passes.",
                          [self.FRELAINE, self.DRIVER], cafe)
        issues = plan_lint.presence_issues(seen)
        self.assertEqual([(i.panel_index, i.character) for i in issues], [(1, 'Janet-Marie-Patzig')])
        self.assertIn('area of both places', issues[0].message)
        area = self._plan("Through the window, Janet's hands lie flat on the table.",
                          [self.FRELAINE, self.DRIVER, self.JANET])
        self.assertEqual(plan_lint.presence_issues(area), [])

    def test_one_speakers_run_is_one_sentence_for_the_fragment_check(self):  # S5.1 P4
        source = '“When I had my Victim in the sights—when I saw how easily I could—I could—”'
        seed = 'Janet: “When I had my Victim in the sights—” / Janet: “when I saw how easily I could—I could—”'
        self.assertEqual(plan_lint.fragment_issues({'episodes': [{'episode_id': 5, 'scenes': [scene([seed])]}]},
                                                   source), [])

    def test_a_sentence_split_in_two_by_the_seed_is_whole(self):  # Sevens.07 S4.3 P10
        source = '“I got the idea I’d like to commit a murder, so I signed for ECB.”'
        seed = 'Janet: “I got the idea I’d like to commit a murder. So I signed for ECB.”'
        self.assertEqual(plan_lint.fragment_issues({'episodes': [{'episode_id': 4, 'scenes': [scene([seed])]}]},
                                                   source), [])

    def test_time_passing_inside_a_scene_is_a_cut(self):  # S5.1 P7: afternoon talk, then supper at dusk
        block = 'P1 [dialogue | MS | Cafe]:\nACTION: talk.\nP2 [narrative | MS | Cafe]:\nACTION: Time has passed: the sun is low.'
        play = {'episodes': [{'episode_id': 5, 'scenes': [{'scene_local_id': 1, 'scene_instructions': block}]}]}
        [issue] = plan_lint.cut_issues(play)
        self.assertEqual(issue.panel_index, 2)

    def test_a_thought_in_plain_narration_is_a_beat(self):  # S4: the Tens Club motive was lost, every quote voiced
        source = ('The taxi crawled by the cafe.\n\n'
                  'It’s too easy, he told himself. He was used to a real chase.\n\n'
                  'How could he be proud of this one? What would the Tens Club say?\n\n'
                  '“Are you a Victim?” he asked.')
        self.assertEqual(plan_lint.beats(source), [(1, 'thought'), (2, 'thought'), (3, 'line')])


class LooksAndCarsTests(unittest.TestCase):
    def test_a_character_never_wears_another_persons_look(self):
        sp = {'episodes': [{'episode_id': 1, 'scenes': [{'scene_local_id': 2, 'entry_state': [
            {'character': 'English-Girl', 'visual_ref': 'Unnamed-Tourist'}]}]}]}
        item = episodes.canonical_people(sp, REFS)['episodes'][0]['scenes'][0]['entry_state'][0]
        self.assertEqual(item['visual_ref'], 'English-Girl')

    def test_a_car_the_scene_is_not_set_in_is_its_exterior(self):
        self.assertEqual(cast.seen_from('Cadillac', REFS, ['Annex-Driveway']), 'Cadillac-Exterior')
        self.assertEqual(cast.seen_from('Cadillac', REFS, ['Cadillac']), 'Cadillac-Interior-From-Entrance')
        bus = {'Old-Bus-View-From-Entrance': {'type': 'Room'}, 'Old-Bus-Exterior': {'type': 'Vehicle'},
               'Truck-With-Container-Exterior': {'type': 'Vehicle'},
               'House-View-From-Entrance': {'type': 'Room'}, 'House-Exterior': {'type': 'Outdoor'}}
        self.assertEqual(cast.seen_from('Old-Bus-View-From-Entrance', bus, ['Highway']), 'Old-Bus-Exterior')
        self.assertEqual(cast.seen_from('container-truck', bus, ['Highway']), 'Truck-With-Container-Exterior')
        self.assertEqual(cast.seen_from('House-View-From-Entrance', bus, ['Highway']), 'House-View-From-Entrance')
        merged = {'location': 'Annex-Driveway', 'panels': [
            {'references': ['Cadillac'], 'location_references': ['Annex-Driveway'], 'state': {'actors': []}}]}
        canonical_panel_refs(merged, REFS)
        self.assertEqual(merged['panels'][0]['references'], ['Cadillac-Exterior'])
        p1a = {'panels': [{'state': {'actors': [], 'props': [{'name': 'Cadillac'}]}}]}
        canonical_refs(p1a, REFS, ['Annex-Driveway'])
        self.assertEqual(p1a['panels'][0]['state']['props'][0]['name'], 'Cadillac-Exterior')

    def test_an_area_listing_the_car_still_sees_it_from_where_the_panel_stands(self):  # nobody got in
        area = {'location': 'Annex-Driveway', 'environment': {'kind': 'area', 'places': ['Annex-Driveway', 'Cadillac']},
                'panels': [{'references': ['Cadillac-Interior-From-Entrance'],
                            'location_references': ['Annex-Driveway-View-Opposite'], 'state': {'actors': []}},
                           {'references': ['Cadillac'], 'location_references': ['Cadillac-Interior-From-Entrance'],
                            'state': {'actors': []}}]}
        canonical_panel_refs(area, REFS)
        self.assertEqual([p['references'] for p in area['panels']],
                         [['Cadillac-Exterior'], ['Cadillac-Interior-From-Entrance']])
        p1a = {'panels': [{'state': {'place': 'Annex-Driveway', 'actors': [], 'props': [{'name': 'Cadillac'}]}},
                          {'state': {'place': 'Cadillac', 'actors': [], 'props': [{'name': 'Cadillac'}]}}]}
        canonical_refs(p1a, REFS, ['Annex-Driveway', 'Cadillac'])
        self.assertEqual([p['state']['props'][0]['name'] for p in p1a['panels']],
                         ['Cadillac-Exterior', 'Cadillac-Interior-From-Entrance'])

    def test_a_car_parked_by_its_parallel_action_rests_at_its_anchor(self):
        anchors = {'room_m': [18, 16], 'objects': [], 'zones': [{'id': 'annex-verandah-apron', 'x': 0.52, 'y': 0.3}]}
        state = {'actors': [], 'props': [{'name': 'Cadillac-Exterior', 'position': 'at [annex-verandah-apron]',
                                          'parallel_action': 'parked stationary on the gravel apron'}]}
        self.assertEqual(resting_props(state, anchors), (('Cadillac-Exterior', 'annex-verandah-apron'),))


class PromptRuleTests(unittest.TestCase):
    def test_the_episode_plan_keeps_a_secret_until_its_reveal(self):
        self.assertIn('SECRET KEPT UNTIL ITS REVEAL', _substitute('{{SECRET_KEPT}}', {}))


class ShownNotToldTests(unittest.TestCase):
    """Unforgiven S3: the rifleman 'sees Davey jerk and go down', and no panel of the canyon showed the hit."""
    def plan(self, canyon, kind='crosscut'):
        blocks = [('Canyon', canyon), ('Boulders', 'Munny fires. He sees Davey jerk and go down in the dust.')]
        text = '\n'.join(f'P{i} [action | WS | {place}]:\nACTION: {action}' for i, (place, action) in enumerate(blocks, 1))
        return {'episodes': [{'episode_id': 1, 'scenes': [{
            'scene_local_id': 3, 'location': 'Canyon', 'panel_count': 2, 'scene_instructions': text,
            'environment': {'kind': kind, 'places': ['Canyon', 'Boulders']}}]}]}

    def test_an_event_only_told_by_its_watcher_is_flagged(self):
        [issue] = plan_lint.seen_issues(self.plan('Davey crawls toward the rocks.'))
        self.assertEqual(issue.panel_index, 2)
        self.assertIn('jerk and go down', issue.message)

    def test_an_event_shown_there_or_in_one_place_is_not(self):
        self.assertEqual(plan_lint.seen_issues(self.plan('Davey jerks and goes down in the dust.')), [])
        self.assertEqual(plan_lint.seen_issues(self.plan('Davey crawls toward the rocks.', 'single')), [])

    def told(self, action, there='Davey crawls toward the rocks.'):
        plan = self.plan(there)
        scene = plan['episodes'][0]['scenes'][0]
        head, last = scene['scene_instructions'].rsplit('ACTION:', 1)
        return [i.message for i in plan_lint.seen_issues({'episodes': [{'episode_id': 1, 'scenes': [
            {**scene, 'scene_instructions': f'{head}ACTION: {action}'}]}]})]

    def test_a_deed_of_the_other_place_told_here_is_flagged(self):
        """Unforgiven S3P5: 'Munny fires. On the floor Davey jerks hard' was a panel of the ledge; nobody saw the hit."""
        [message] = self.told('Munny fires. On the floor Davey jerks hard and flops onto his side.')
        self.assertIn('jerks hard', message)

    def test_one_shown_there_a_voice_and_whoever_acts_here_are_not(self):
        self.assertEqual(self.told('Munny fires. On the floor Davey jerks hard.', 'Davey jerks hard in the dust.'), [])
        self.assertEqual(self.told('Munny fires. From below Davey calls for water.'), [])
        self.assertEqual(self.told('Davey climbs onto the ledge.'), [])


class PackedTurnTests(unittest.TestCase):
    def test_a_turn_of_six_beats_needs_a_scene_with_no_room(self):
        action = 'Ned aims. He stops. He looks up. He shakes. He lowers the rifle. He turns away.'
        plan = {'episodes': [{'episode_id': 1, 'scenes': [{
            'scene_local_id': 2, 'panel_count': 1, 'scene_instructions': f'P1 [pivot | MS | Boulders]:\nACTION: {action}'}]}]}
        self.assertEqual([i.panel_index for i in plan_lint.packed_issues(plan, 12)], [1])
        self.assertEqual(plan_lint.packed_issues(plan, 1), [])
