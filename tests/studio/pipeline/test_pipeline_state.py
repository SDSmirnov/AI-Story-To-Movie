"""screenplay --resume trusts pipeline_state.json only for the novel that wrote it."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock


from lib.commands import screenplay
from lib.core.project import Project
from lib.core.state import ProjectState


class ResumeBindingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.project = Project()
        self.project.output_dir = self.root / 'out'
        self.project.output_dir.mkdir()

    def _screenplay(self, text):
        novel = self.root / 'novel.txt'
        novel.write_text(text, encoding='utf-8')
        seen = []

        def master(*a, state, **kw):
            seen.append(state.episodes_done())
            state.mark_episodes_done(1)

        args = SimpleNamespace(style='s', llm='debug', novel=str(novel), resume=True, episodes_only=True)
        with mock.patch.object(screenplay, 'load_project', return_value=(self.project, {'screenplay': ''}, {})), \
                mock.patch.object(screenplay, '_make_llm'), \
                mock.patch.object(screenplay, 'load_character_refs'), \
                mock.patch.object(screenplay, 'analyze_scenes_master', side_effect=master):
            screenplay.cmd_screenplay(args)
        return seen[0]

    def test_resume_keeps_progress_for_the_same_novel(self):
        self._screenplay('Глава 1')
        self.assertTrue(self._screenplay('Глава 1'))

    def test_another_novel_starts_from_scratch(self):
        self._screenplay('Глава 1')
        self.assertFalse(self._screenplay('Глава 2'))

    def test_a_legacy_state_without_a_source_is_adopted(self):
        legacy = ProjectState.load(self.project.state_path())
        legacy.mark_episodes_done(1)
        self.assertTrue(self._screenplay('Глава 1'))
        self.assertFalse(self._screenplay('Глава 2'))


class DispositionsTests(unittest.TestCase):
    def test_scenes_finds_the_chapter_whose_text_logic_rewrote(self):
        """The novel's text is not the bible's (`logic` fixed it), so its hash finds no chapter: its file name did."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'pipeline_state.json'
            state = ProjectState.load(path)
            state.bind_source('sha-novel')  # a state from before chapters were kept
            state.mark_episodes_done(1)
            state.bind_source('sha-novel', 's01e001')
            state = ProjectState.load(path)
            self.assertTrue(state.episodes_done())
            bible = {'chapters': [{'id': 's01e001', 'sha': 'sha-fixed'}]}
            self.assertEqual(screenplay.cast.chapter_of(bible, state.chapter, state.source_sha256), 's01e001')
            state.bind_source('sha-other')
            self.assertEqual((state.chapter, state.episodes_done()), ('', False))

    def test_both_commands_give_the_model_the_chapters_dispositions(self):
        class Asked(Exception):
            """The model is made: its system prompt is final."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'appendix').mkdir()
            (root / 'appendix' / 's01e001.md').write_text('=== INITIAL DISPOSITIONS ===\n- Ninja: 50 m from Joshua', encoding='utf-8')
            novel = root / 's01e001.txt'
            novel.write_text('Глава 1', encoding='utf-8')
            project = Project()
            project.output_dir = root / 'out'
            project.output_dir.mkdir()
            bible = {'chapters': [{'id': 's01e001', 'sha': 'sha-fixed', 'path': str(novel)}]}

            def system_prompt(command, **stop):
                with mock.patch.multiple(screenplay, load_project=lambda style: (project, {'screenplay': 'RULES'}, {}),
                                         load_bible=lambda _: bible, load_character_refs=mock.Mock(),
                                         **{'_make_llm': mock.Mock(), '_require_anchors': mock.Mock(), **stop}), self.assertRaises(Asked):
                    make = screenplay._make_llm
                    command(SimpleNamespace(style='s', llm='debug', novel=str(novel), scene='all'))
                return make.call_args.kwargs['system_prompt']
            # past the model, so the state is bound; then `scenes` knows the chapter from it
            self.assertIn('Ninja: 50 m', system_prompt(screenplay.cmd_screenplay, analyze_scenes_master=mock.Mock(side_effect=Asked)))
            self.assertIn('Ninja: 50 m', system_prompt(screenplay.cmd_scenes, _require_anchors=mock.Mock(side_effect=Asked)))

    def test_the_chapters_dispositions_join_the_system_prompt(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / 'appendix').mkdir()
            (Path(tmp) / 'appendix' / 's01e001.md').write_text(
                '=== INITIAL DISPOSITIONS ===\n- Ninja: 50 m from Joshua\n=== LOCATION REGISTRY ===\n- Field: 40 × 170 × 9 m', encoding='utf-8')
            bible = {'chapters': [{'id': 's01e001', 'path': f'{tmp}/s01e001.txt'}]}
            for chapter, there in (('s01e001', True), ('s01e002', False), (None, False)):
                prompts = {'screenplay': 'RULES'}
                screenplay._add_dispositions(prompts, bible, chapter)
                self.assertEqual('Ninja: 50 m from Joshua' in prompts['screenplay'], there)
                self.assertNotIn('170', prompts['screenplay'])
            prompts = {'screenplay': 'RULES'}
            screenplay._add_dispositions(prompts, None, None)
            self.assertEqual(prompts['screenplay'], 'RULES')


class ScreenplayVoicesTests(unittest.TestCase):
    setUp = ResumeBindingTests.setUp

    def test_screenplay_keeps_one_voice_per_character(self):
        """merge_scenes normalized voices; the screenplay command, which renumbers on its own, did not."""
        novel = self.root / 'novel.txt'
        novel.write_text('Глава 1', encoding='utf-8')
        scenes = [{'scene_id': i, 'panels': [{'dialogue': 'Макс (муж.): Стой.', 'voiceover': 'Поздно.',
                                              'voiceover_settings': {'actor': 'Max', 'gender': g, 'age': a}}]}
                   for i, (g, a) in enumerate((('male', '40s'), ('female', '20s')), 1)]
        args = SimpleNamespace(style='s', llm='debug', novel=str(novel), resume=False, episodes_only=False)
        with mock.patch.object(screenplay, 'load_project', return_value=(self.project, {'screenplay': ''}, {})), \
                mock.patch.object(screenplay, '_make_llm'), \
                mock.patch.object(screenplay, 'load_character_refs'), \
                mock.patch.object(screenplay, '_require_anchors'), \
                mock.patch.object(screenplay, 'export_image_prompt'), \
                mock.patch.object(screenplay, 'renumber', side_effect=lambda old, new, *_: new), \
                mock.patch.object(screenplay, 'analyze_scenes_master', return_value={'scenes': scenes}):
            screenplay.cmd_screenplay(args)
        panels = [p for s in json.loads((self.project.output_dir / 'animation_metadata.json').read_text())['scenes']
                  for p in s['panels']]
        self.assertEqual({(p['voiceover_settings']['gender'], p['voiceover_settings']['age']) for p in panels},
                         {('male', '40s')})
        self.assertEqual({p['dialogue'] for p in panels}, {'Макс (м): Стой.'})


