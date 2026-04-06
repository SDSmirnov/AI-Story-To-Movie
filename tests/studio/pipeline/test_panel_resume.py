"""panel-by-panel-with-qa: resume by QA record, never refine an unjudged panel."""
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from PIL import Image


from lib.animation.base import qa_failed
from lib.commands import storyboard
from lib.core.project import Project
from lib.studio.refs.ref_resolver import _prior_panel_status


def _png(color):
    buf = io.BytesIO()
    Image.new('RGB', (16, 9), color).save(buf, format='PNG')
    return buf.getvalue()


class PanelResumeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.project = Project()
        self.project.panels_dir = root / 'panels'
        self.project.refined_dir = root / 'refined'
        self.project.ref_dir = root / 'refs'
        self.project.output_dir = root
        for d in (self.project.panels_dir, self.project.refined_dir, self.project.ref_dir):
            d.mkdir()
        self.png = self.project.panels_dir / '001_01_static.png'
        self.scene = {'scene_id': 1, 'panels': [{'panel_index': 1}]}

    def _run(self, verdicts, skip_existing=False, refine=False, max_attempts=2):
        renders, judged = [], []

        def refined(*args, **kwargs):
            (self.project.refined_dir / '001_01_static_refined.png').write_bytes(_png((0, 9, 0)))
            return True

        def render(*args, **kwargs):
            renders.append(1)
            self.png.write_bytes(_png((len(renders), 0, 0)))
            return True

        def judge(**kwargs):
            judged.append(1)
            return verdicts.pop(0)

        args = SimpleNamespace(max_attempts=max_attempts, threshold=5, skip_existing=skip_existing)
        with mock.patch.object(storyboard, '_render_single_panel', side_effect=render), \
                mock.patch.object(storyboard, 'analyze_panel', side_effect=judge), \
                mock.patch.object(storyboard, 'load_ref_catalog', return_value={}), \
                mock.patch.object(storyboard, 'refine_panel', side_effect=refined if refine else None,
                                  return_value=False) as refine:
            failed = storyboard._panel_by_panel_scene(
                self.scene, {'scenes': [self.scene]}, None, args, self.project, {},
                {'image_generation': {}}, None, None)
        return failed, len(renders), len(judged), refine.call_count

    def test_resume_skips_passed_panels_and_rejudges_unpassed_ones(self):
        self.assertEqual(self._run([{'needs_refinement': False, 'fidelity': 9}]), (0, 1, 1, 0))
        # Passed and unchanged: no render, no QA.
        self.assertEqual(self._run([], skip_existing=True), (0, 0, 0, 0))
        # Image changed since it passed: QA again, but do not re-render.
        self.png.write_bytes(_png((9, 9, 9)))
        self.assertEqual(self._run([{'needs_refinement': False, 'fidelity': 9}],
                                   skip_existing=True), (0, 0, 1, 0))

    def test_a_panel_accepted_by_hand_is_passed_until_its_image_changes(self):
        self._run([{'needs_refinement': True, 'fidelity': 2}], max_attempts=1)
        record = self.png.with_suffix('.qa.json')
        self.assertEqual(json.loads(record.read_text())['status'], 'failed')
        with mock.patch.object(storyboard, 'load_project', return_value=(self.project, {}, {})):
            storyboard.cmd_accept_panel(SimpleNamespace(style='x', scene=1, panel=1, reference=False))
            with self.assertRaises(SystemExit):
                storyboard.cmd_accept_panel(SimpleNamespace(style='x', scene=1, panel=2, reference=False))
        self.assertEqual(json.loads(record.read_text())['fidelity'], 2)  # the judge's verdict stays beside the word
        self.assertFalse(qa_failed(self.png))
        self.assertEqual(_prior_panel_status(self.png), 'passed')
        self.assertEqual(self._run([], skip_existing=True), (0, 0, 0, 0))
        self.png.write_bytes(_png((9, 9, 9)))
        self.assertEqual(self._run([{'needs_refinement': False, 'fidelity': 9}], skip_existing=True), (0, 0, 1, 0))

    def test_a_plain_accept_makes_no_scene_reference_of_an_image_once_approved_as_one(self):
        self.png.write_bytes(_png((1, 1, 1)))
        for image, reference in (((1, 1, 1), True), ((9, 9, 9), False)):
            self.png.write_bytes(_png(image))
            with mock.patch.object(storyboard, 'load_project', return_value=(self.project, {}, {})):
                storyboard.cmd_accept_panel(SimpleNamespace(style='x', scene=1, panel=1, reference=reference))
            self.assertEqual(bool(json.loads(self.png.with_suffix('.qa.json').read_text()).get('scene_reference')), reference)

    def test_a_panel_off_its_plan_only_may_be_shot(self):
        off = {'needs_refinement': True, 'fidelity': 3, 'viewer_ok': True}
        self.assertEqual(self._run([off], max_attempts=1)[0], 0)
        self.assertEqual(json.loads(self.png.with_suffix('.qa.json').read_text())['status'], 'off-plan')
        self.assertFalse(qa_failed(self.png))
        self.assertEqual(self._run([{**off, 'viewer_ok': False}], max_attempts=1)[0], 1)
        self.assertTrue(qa_failed(self.png))

    def test_a_judged_scene_leaves_its_contact_sheet(self):
        self._run([{'needs_refinement': False, 'fidelity': 9}])
        self.assertTrue((self.project.output_dir / 'scene_001_contact_sheet.png').exists())

    def test_without_skip_existing_an_existing_panel_is_rendered_again(self):
        self.png.write_bytes(_png((9, 9, 9)))
        self.assertEqual(self._run([{'needs_refinement': False, 'fidelity': 9}]), (0, 1, 1, 0))

    def test_a_failed_render_is_never_judged_as_the_old_image(self):
        """S3P6: the render skipped an existing PNG and the judge failed the old image again."""
        self.png.write_bytes(_png((9, 9, 9)))
        with mock.patch.object(storyboard, '_render_single_panel', return_value=False), \
                mock.patch.object(storyboard, 'analyze_panel') as judge, \
                mock.patch.object(storyboard, 'load_ref_catalog', return_value={}):
            storyboard._panel_by_panel_scene(self.scene, {'scenes': [self.scene]}, None,
                                             SimpleNamespace(max_attempts=2, threshold=5, skip_existing=False),
                                             self.project, {}, {'image_generation': {}}, None, None)
        judge.assert_not_called()

    def test_a_panel_nobody_judged_did_not_fail(self):
        """--max-attempts 0 wrote 'failed': no prior shot for the next panel, and no clip."""
        storyboard._panel_qa_path(self.png).write_text('{"status": "failed"}')
        self.assertEqual(self._run([], max_attempts=0), (0, 1, 0, 0))
        self.assertFalse(storyboard._panel_qa_path(self.png).exists())

    def test_judge_failure_is_never_refined_and_counts_as_failed(self):
        failed, renders, judged, refines = self._run(
            [{'needs_refinement': True, 'api_error': True, 'fidelity': 0}])
        self.assertEqual((failed, renders, judged, refines), (1, 1, 1, 0))
        self.assertTrue(storyboard._panel_qa_path(self.png).exists())
        self.assertFalse(storyboard._panel_qa_passed(self.png))

    def test_an_accepted_refinement_is_judged_once(self):
        failed, _, judged, refines = self._run(
            [{'needs_refinement': True, 'fidelity': 5}, {'needs_refinement': False, 'fidelity': 9}],
            refine=True)
        self.assertEqual((failed, judged, refines), (0, 2, 1))
        self.assertEqual(self.png.read_bytes(), _png((0, 9, 0)))

    def test_a_rejected_refinement_does_not_rejudge_the_unchanged_original(self):
        with self.assertLogs(storyboard.logger, 'INFO') as logs:
            failed, _, judged, refines = self._run(
                [{'needs_refinement': True, 'fidelity': 6},
                 {'needs_refinement': True, 'fidelity': 6, 'critical_artifacts': ['[CRITICAL] extra rifle']}],
                refine=True)
        self.assertEqual((failed, judged, refines), (1, 2, 1))
        self.assertTrue(any('1 refinement(s) rejected' in line for line in logs.output))
        self.assertEqual(self.png.read_bytes(), _png((1, 0, 0)))

    def test_the_record_keeps_the_verdict_on_the_kept_image(self):
        """WWIMF S01E01: five panels failed and the record said only 'failed'; the reasons lived in the console."""
        import json
        self._run([{'needs_refinement': True, 'fidelity': 6, 'artifacts': ['BLOCKING: Groom right of Evelin'],
                    'refinement_prompt': 'swap them'},
                   {'needs_refinement': True, 'fidelity': 4, 'critical_artifacts': ['[CRITICAL] extra arm']}],
                  refine=True)
        record = json.loads(storyboard._panel_qa_path(self.png).read_text(encoding='utf-8'))
        self.assertEqual((record['status'], record['attempts'], record['fidelity']), ('failed', 2, 6))
        self.assertEqual(record['artifacts'], ['BLOCKING: Groom right of Evelin'])


