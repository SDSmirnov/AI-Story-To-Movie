"""accept-panel --reference: one approved panel is the picture of its scene, whatever the judge scored."""
import json

from lib.studio.refs.ref_resolver import select_prior_shot
from tests.studio.artist.test_prior_shot import PriorShotFixture, write_panel, write_qa


class SceneReferenceTests(PriorShotFixture):
    def approve(self, index):
        png = write_panel(self.project, 1, index)
        write_qa(png, 'accepted')
        record = png.with_suffix('.qa.json')
        record.write_text(json.dumps({**json.loads(record.read_text()), 'scene_reference': True}))
        return png

    def chosen(self, scene, index):
        ref = select_prior_shot(scene['panels'][index - 1], scene, self.project)
        return ref and ref.name

    def test_it_serves_other_views_and_earlier_panels(self):
        scene = self.scene([self.panel(1, 'Office-View-To-Entrance'), self.panel(2), self.panel(3)])
        self.approve(3)
        write_qa(write_panel(self.project, 1, 1), 'passed')
        self.assertEqual(self.chosen(scene, 1), 'Scene-Reference-P03')
        self.assertEqual(self.chosen(scene, 2), 'Scene-Reference-P03')

    def test_it_is_not_its_own_reference_nor_another_place_or_time(self):
        cut = self.panel(3, state={'time_cut': True})
        scene = self.scene([self.panel(1), self.panel(2, 'Hall-View-From-Entrance'), cut])
        self.approve(1)
        self.assertEqual([self.chosen(scene, i) for i in (1, 2, 3)], [None, None, None])

    def test_a_changed_image_is_no_longer_approved(self):
        scene = self.scene([self.panel(1), self.panel(2, 'Office-View-To-Entrance')])
        self.approve(1)
        write_panel(self.project, 1, 1, color='green')
        self.assertIsNone(self.chosen(scene, 2))
