import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock


from lib.core.schemas import SCRIPT_CRITIQUE_SCHEMA
from lib.studio.screenwriter import pipeline, review

CONFIG = {'format': {'panel_count_options': [4, 6, 9]}}
PROMPTS = {'script_critic': 'SCRIPT REVIEW'}


def episode(i, panels=9):
    return {'episode_id': i, 'raw_narrative': f'source {i}', 'rewritten_condensed_narrative': f'story {i}',
            'scenes': [{'scene_local_id': 1, 'location': 'Slopes', 'panel_count': panels, 'scene_instructions': '\n'.join(
                f'P{n} [action | MS | Slopes]:' for n in range(1, panels + 1))}]}


class FakeLLM:
    """Faults episode 2 only; the editor cuts its scene to 6 panels (or returns `edited`)."""

    def __init__(self, edited=...):
        self.edited, self.edits = edited, []

    def make_json(self, prompt, schema):
        if schema is SCRIPT_CRITIQUE_SCHEMA:
            ep = json.loads(prompt.split('EPISODE:\n', 1)[1])['episode_id']
            return {'issues': [{'problem': 'Scene 1 too long', 'fix': 'Cut scene 1 to 6 panels'}] if ep == 2 else []}
        self.edits.append(prompt)
        return {'episodes': [{**episode(99, 6), 'raw_narrative': 'retyped'}]} if self.edited is ... else self.edited


class ReviewTests(unittest.TestCase):
    def test_only_a_faulted_episode_is_rewritten_and_keeps_its_id(self):
        llm, draft = FakeLLM(), {'title': 'T', 'episodes': [episode(1), episode(2), episode(3)]}
        fixed, report = review.review(draft, PROMPTS, CONFIG, llm)
        self.assertEqual([(e['episode_id'], e['scenes'][0]['panel_count']) for e in fixed['episodes']],
                         [(1, 9), (2, 6), (3, 9)])
        self.assertEqual(fixed['episodes'][1]['raw_narrative'], 'source 2')
        self.assertEqual((fixed['title'], [r['episode_id'] for r in report], report[1]['issues'][0]['fix']),
                         ('T', [1, 2, 3], 'Cut scene 1 to 6 panels'))
        [prompt] = llm.edits
        self.assertIn('Scene 1 too long → Cut scene 1 to 6 panels', prompt)
        self.assertIn('EPISODE 2', prompt)

    def test_the_critic_sees_the_neighbouring_episodes(self):
        llm, seen = FakeLLM(), []
        make_json = llm.make_json
        llm.make_json = lambda prompt, schema: seen.append(prompt) or make_json(prompt, schema)
        review.review({'episodes': [episode(1), episode(2), episode(3)]}, PROMPTS, CONFIG, llm)
        middle = next(p for p in seen if '"episode_id": 2' in p.split('EPISODE:', 1)[-1] and 'SCRIPT REVIEW' in p)
        self.assertIn('BEFORE (episode 1): story 1', middle)
        self.assertIn('AFTER (episode 3): story 3', middle)

    def test_the_draft_stands_without_a_rewrite_or_when_it_breaks_continuity(self):
        draft = {'episodes': [episode(1), episode(2)]}
        for edited in (None, {'episodes': []}, {'episodes': [{'episode_id': 2, 'scenes': []}]}):
            fixed, _ = review.review(draft, PROMPTS, CONFIG, FakeLLM(edited))
            self.assertEqual(fixed['episodes'][1], episode(2), edited)
        with mock.patch.object(review.ledger, 'screenplay_issues',
                               side_effect=lambda sp, refs=None, detour_ids=None: [] if sp['episodes'][1]['episode_id'] == 2
                               and sp['episodes'][1]['scenes'][0]['panel_count'] == 9 else ['contradiction']):
            fixed, _ = review.review(draft, PROMPTS, CONFIG, FakeLLM())
        self.assertEqual(fixed['episodes'][1], episode(2))

    def test_a_rewrite_that_drops_the_cliffhanger_leaves_the_draft(self):  # Seventh E3: P12 became 'reversal'
        def ending(hook):
            return {**episode(2), 'scenes': [{**episode(2)['scenes'][0],
                                              'scene_instructions': f"P9 [{hook} | ECU | Slopes]:\nACTION: x"}]}
        draft = {'episodes': [episode(1), ending('cliffhanger')]}
        fixed, _ = review.review(draft, PROMPTS, CONFIG, FakeLLM({'episodes': [ending('reversal_climax')]}))
        self.assertEqual(fixed['episodes'][1], ending('cliffhanger'))
        fixed, _ = review.review(draft, PROMPTS, CONFIG, FakeLLM({'episodes': [ending('cliffhanger')]}))
        self.assertIs(review._cliffhanger(fixed['episodes'][1]), True)

    def test_a_rejected_rewrite_is_asked_again_with_its_reason(self):
        """Sevens.07: one fix outside the rules threw away the four good ones; the editor now hears why, once."""
        def ending(hook):
            return {**episode(2), 'scenes': [{**episode(2)['scenes'][0],
                                              'scene_instructions': f"P9 [{hook} | ECU | Slopes]:\nACTION: x"}]}
        llm = FakeLLM()
        replies = iter([{'episodes': [ending('reversal_climax')]}, {'episodes': [ending('cliffhanger')]}])
        llm.make_json = lambda prompt, schema: (
            FakeLLM().make_json(prompt, schema) if schema is SCRIPT_CRITIQUE_SCHEMA
            else llm.edits.append(prompt) or next(replies))
        fixed, _ = review.review({'episodes': [episode(1), ending('cliffhanger')]}, PROMPTS, CONFIG, llm)
        self.assertIs(review._cliffhanger(fixed['episodes'][1]), True)
        self.assertNotIn('REJECTED', llm.edits[0])
        self.assertIn("YOUR LAST REWRITE WAS REJECTED: drops the draft's cliffhanger", llm.edits[1])
        llm.edits.clear()
        replies = iter([{'episodes': [ending('reversal_climax')]}] * 2)
        fixed, report = review.review({'episodes': [episode(1), ending('cliffhanger')]}, PROMPTS, CONFIG, llm)
        self.assertEqual((report[1]['kept'], report[1]['rejected']), ('draft', ["drops the draft's cliffhanger"] * 2))
        self.assertEqual((report[0]['kept'], 'rejected' in report[0]), ('draft', False))

    def test_a_rewrite_that_repeats_another_episodes_line_is_refused(self):
        """Sevens.07: a rewrite of episode 6 ended on the lines episode 7 opens with."""
        text = 'Janet said, "Wait, you never asked if I love you."'

        def speaking(i, line='', panels=9):
            ep = episode(i, panels)
            ep['scenes'][0]['scene_instructions'] += f'\n  DIALOGUE SEED: Janet (F): “{line}”' if line else ''
            return ep
        line = 'Wait, you never asked if I love you.'
        draft = {'episodes': [episode(1), speaking(2), speaking(3, line)]}
        fixed, report = review.review(draft, PROMPTS, CONFIG, FakeLLM({'episodes': [speaking(2, line)]}), text=text)
        self.assertEqual((report[1]['kept'], fixed['episodes'][1]), ('draft', draft['episodes'][1]))
        self.assertIn('is spoken 2 times', report[1]['rejected'][0])

        class Both(FakeLLM):
            def make_json(self, prompt, schema):
                if schema is SCRIPT_CRITIQUE_SCHEMA:
                    return {'issues': [{'problem': 'Scene 1 is silent', 'fix': 'Speak'}]}
                return {'episodes': [speaking(1, line)]}
        fixed, report = review.review({'episodes': [episode(1), episode(2)]}, PROMPTS, CONFIG, Both(), text=text)
        self.assertEqual([r['kept'] for r in report], ['rewrite', 'draft'])
        self.assertIn('clashes with another rewrite', report[1]['rejected'][-1])

    def test_a_continuity_issue_reaches_the_editor_and_a_repeated_source_does_not(self):
        clean = lambda i: {**episode(i), 'raw_narrative': 'The whole chapter, copied by a weak model. ' * 20}
        llm = FakeLLM()
        llm.make_json = lambda prompt, schema, ask=llm.make_json: (
            {'issues': []} if schema is SCRIPT_CRITIQUE_SCHEMA else ask(prompt, schema))
        plan = {'episodes': [clean(1), clean(2)]}
        self.assertTrue(review.ledger.screenplay_issues(plan))
        review.review(plan, PROMPTS, CONFIG, llm)
        self.assertEqual(llm.edits, [])
        torn = review.ledger.Issue('2.1', 'entry', 'Janet', 'visual_ref Janet → Janet-Old across a continuous cut')
        with mock.patch.object(review.ledger, 'screenplay_issues', return_value=[torn]):
            review.review(plan, PROMPTS, CONFIG, llm)
        self.assertEqual(['EPISODE 2' in p and 'Janet-Old across' in p for p in llm.edits], [True])

    def test_a_scene_no_issue_names_keeps_its_shot_scales(self):
        """Unforgiven: a note on scene 2 turned the WS of scene 1 that held three horrified cowboys into an MS."""
        def scenes(*scales):
            return {**episode(2), 'scenes': [
                {'scene_local_id': n, 'location': 'Slopes', 'panel_count': 4, 'scene_instructions': '\n'.join(
                    f"P{k} [impact | {scale} | Slopes]:\nACTION: a | b" for k in range(4 * n - 3, 4 * n + 1))}
                for n, scale in enumerate(scales, 1)]}

        def scales(problem):
            llm = FakeLLM({'episodes': [scenes('CU', 'CU')]})
            make_json = llm.make_json
            llm.make_json = lambda prompt, schema: ({'issues': [{'problem': problem, 'fix': 'a CU'}]}
                                                    if schema is SCRIPT_CRITIQUE_SCHEMA else make_json(prompt, schema))
            fixed, _ = review.review({'episodes': [scenes('WS', 'WS')]}, PROMPTS, CONFIG, llm)
            return [review._SHOT_SCALE.search(s['scene_instructions'])[2] for s in fixed['episodes'][0]['scenes']]

        self.assertEqual(scales('Scene 2 P6: monotony'), ['WS', 'CU'])
        self.assertEqual(scales('S2.1 P2 : crowded'), ['CU', 'WS'])
        self.assertEqual(scales('The whole episode is flat'), ['CU', 'CU'])

    def test_the_critic_sees_the_bible_detours(self):
        seen = []
        llm = FakeLLM()
        make_json = llm.make_json
        llm.make_json = lambda prompt, schema: seen.append(prompt) or make_json(prompt, schema)
        review.review({'episodes': [episode(1)]}, PROMPTS, CONFIG, llm, scope={'detours': []})
        self.assertIn('BIBLE DETOURS', seen[0])
        self.assertIn('PANELS PER SCENE: [4, 6, 9]', seen[0])  # Sevens.07: a split P20 took a 20-panel scene to 22

    def test_a_failing_critic_or_editor_leaves_the_draft(self):
        draft = {'episodes': [episode(1), episode(2)]}
        for broken in ('critic', 'editor'):
            llm = FakeLLM()
            make_json = llm.make_json

            def failing(prompt, schema, broken=broken):
                if (schema is SCRIPT_CRITIQUE_SCHEMA) == (broken == 'critic'):
                    raise ValueError('bad JSON')
                return make_json(prompt, schema)

            llm.make_json = failing
            fixed, report = review.review(draft, PROMPTS, CONFIG, llm)
            self.assertEqual(fixed['episodes'], draft['episodes'], broken)
        with self.assertRaises(SystemExit):
            llm = FakeLLM()
            llm.make_json = mock.Mock(side_effect=SystemExit('402'))
            review.review(draft, PROMPTS, CONFIG, llm)


class PipelineReviewTests(unittest.TestCase):
    def run_phase_1(self, review_script):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(pipeline, 'analyze_episodes_master',
                                  return_value={'episodes': [episode(1), episode(2)]}), \
                mock.patch.object(pipeline, 'review', wraps=review.review) as reviewed:
            pipeline.analyze_scenes_master('text', PROMPTS, CONFIG, FakeLLM(), output_dir=Path(d),
                                           episodes_only=True, review_script=review_script)
            files = {p.name: json.loads(p.read_text()) for p in Path(d).glob('*.json')}
        return reviewed.called, files

    def test_the_breakdown_is_reviewed_and_both_versions_kept(self):
        called, files = self.run_phase_1(True)
        self.assertTrue(called)
        self.assertEqual(files['animation_episodes.draft.json']['episodes'][1]['scenes'][0]['panel_count'], 9)
        self.assertEqual(files['animation_episodes.json']['episodes'][1]['scenes'][0]['panel_count'], 6)
        self.assertEqual([r['episode_id'] for r in files['animation_episodes.critique.json']], [1, 2])

    def test_no_review_writes_the_breakdown_as_it_came(self):
        called, files = self.run_phase_1(False)
        self.assertFalse(called)
        self.assertEqual(sorted(files), ['animation_episodes.json'])


