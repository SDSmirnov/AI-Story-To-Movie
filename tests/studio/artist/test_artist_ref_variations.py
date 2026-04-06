"""Artist ref variations behavior."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from PIL import Image
from lib.core.project import Project
from lib.studio.artist.ref_render import _render_single_ref, _topo_sort_refs, render_character_refs


def _tmpdir(case):
    path = Path(tempfile.mkdtemp())
    case.addCleanup(shutil.rmtree, path, ignore_errors=True)
    return path


class _FakeImageLLM:
    def __init__(self):
        self.calls = []

    def make_image(self, prompt, refs=None, aspect_ratio=None, image_size=None):
        self.calls.append({'prompt': prompt, 'refs': refs, 'image_size': image_size})
        return b'png-bytes'


class VariationIdentityLabel(unittest.TestCase):
    def _labels(self, char, config=None):
        call = self._rendered(char, config).calls[0]
        return [r for r in call['refs'] if isinstance(r, str)], call['prompt']

    def _rendered(self, char, config=None):
        tmp = _tmpdir(self)
        project = Project(output_dir=tmp, ref_dir=tmp, panels_dir=tmp / 'panels')
        for name in ('alisa', 'alisa-shot'):  # safe_name() lowercases ref files
            Image.new('RGB', (4, 4)).save(tmp / f'{name}.png')
        llm = _FakeImageLLM()
        project.character_info[char['name']] = char
        _render_single_ref(char, config or {}, project, llm)
        return llm

    def test_a_motorcycle_has_no_drive_side(self):
        _, prompt = self._labels({'name': 'Bike-Exterior', 'type': 'Vehicle', 'visual_desc': 'a police motorcycle'})
        self.assertNotIn('DRIVE SIDE', prompt)

    def test_a_car_interior_says_where_the_picture_has_the_wheel(self):
        """Hitchhiker: 'right-front driver seat on image-left' looking forward drew the English BMW left-hand drive."""
        _, prompt = self._labels({'name': 'BMW-Interior-To-Entrance', 'type': 'Vehicle', 'visual_desc': 'a saloon, a right-hand driver seat',
                                  'drive_side': 'rhd'})
        self.assertIn("driver's seat are at image-right", prompt)

    def test_variation_parent_is_an_identity_anchor(self):
        labels, prompt = self._labels({'name': 'Alisa-Gown', 'type': 'Character', 'visual_desc': 'gown',
                                       'style_reference': 'Alisa', 'character_ref': 'Alisa'})
        self.assertIn('SAME PERSON', labels[0])
        self.assertIn('Full-height figure', prompt)
        self.assertIn('no character sheet', prompt)
        self.assertNotIn('Close-up', prompt)

    def test_a_look_that_adds_to_another_is_drawn_from_both(self):
        limping = {'name': 'Alisa-Limping', 'type': 'Character', 'visual_desc': 'blood, a splint', 'style_reference': 'Alisa',
                   'character_ref': 'Alisa', 'parent_variant': 'Alisa-Shot'}
        labels, _ = self._labels(limping)
        self.assertEqual(['SAME PERSON: "Alisa"' in labels[0], 'THE LOOK BEFORE: "Alisa-Shot"' in labels[1]], [True, True])
        self.assertIn('take no face, age or expression from it', labels[1])
        labels, _ = self._labels({**limping, 'parent_variant': 'Alisa-Gone'})
        self.assertEqual(len(labels), 1)
        shot = {'name': 'Alisa-Shot', 'style_reference': 'Alisa'}
        order = [c['name'] for c, _ in _topo_sort_refs([(limping, None), (shot, None), ({'name': 'Alisa'}, None)])]
        self.assertEqual(order, ['Alisa', 'Alisa-Shot', 'Alisa-Limping'])

    def test_the_config_names_the_portrait_backdrop(self):
        char = {'name': 'Bob', 'type': 'Character', 'visual_desc': 'suit', 'style_reference': 'Alisa'}
        self.assertIn('on a plain dark studio backdrop.', self._labels(char)[1])
        light = {'reference_characters': {'backdrop': 'plain light-grey studio backdrop'}}
        self.assertIn('on a plain light-grey studio backdrop.', self._labels(char, light)[1])

    def test_a_member_of_a_kind_is_drawn_from_its_design(self):
        """The Monster: Gorsid had a crown of lens eyes, Yoal two eyes in his chest, each drawn from its own words."""
        tmp = _tmpdir(self)
        project, llm = Project(output_dir=tmp, ref_dir=tmp, panels_dir=tmp / 'panels'), _FakeImageLLM()
        for card in ({'name': 'Gorsid', 'type': 'Character', 'visual_desc': 'a tall Ganae', 'style_reference': 'Ganae'},
                     {'name': 'Ganae', 'type': 'Character', 'visual_desc': 'two eyes', 'design': True}):
            (tmp / f"{card['name'].lower()}.json").write_text(json.dumps(card))
        Image.new('RGB', (4, 4)).save(tmp / 'ganae.png')
        render_character_refs({}, {}, llm, project)
        self.assertEqual(['DESIGN of the Ganae' in c['refs'][1] for c in llm.calls], [True])

    def test_a_truth_view_is_drawn_with_the_cards_of_its_objects(self):
        """The Monster: the chamber's communicator was a 2.2 m console, its card a 1.2 m cabinet."""
        vocabulary = [{'id': 'console', 'ref': 'Alisa'}, {'id': 'table'}, {'id': 'gone', 'ref': 'Not-Rendered'}]
        for view, drawn in (('View-From-Entrance', 1), ('View-To-Entrance', 1), ('View-From-Left-Wall', 0)):
            llm = self._rendered({'name': f'Hall-{view}', 'type': 'Room', 'visual_desc': 'A hall.', 'room_vocabulary': vocabulary})
            labels = [r for r in llm.calls[0]['refs'] or [] if isinstance(r, str)]
            self.assertEqual(['IMAGE 1 — OBJECT console:' in label for label in labels], [True] * drawn, view)

    def test_an_object_behind_the_camera_is_not_attached(self):
        """A broom named there was drawn all the same; the texts write an id as `id` or `[id]`."""
        for listed, drawn in (('`console`', 0), ('`[console]`', 0), ('`console-stripe`', 1)):
            llm = self._rendered({'name': 'Hall-View-To-Entrance', 'type': 'Room', 'room_vocabulary': [{'id': 'console', 'ref': 'Alisa'}],
                                  'visual_desc': f'A hall. Behind the camera, not visible: {listed}. Empty room.'})
            self.assertEqual(len(llm.calls[0]['refs'] or []), 2 * drawn, listed)

    def test_plain_style_reference_keeps_style_label(self):
        labels, prompt = self._labels({'name': 'Desk-Lamp', 'type': 'Object', 'visual_desc': 'lamp',
                                       'style_reference': 'Alisa'})
        self.assertIn('Visual style reference', labels[0])
        self.assertIn('The whole object in frame', prompt)
        self.assertNotIn('expression', prompt)
