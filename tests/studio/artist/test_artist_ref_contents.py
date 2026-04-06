"""Artist ref contents behavior."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from PIL import Image
from lib.core.project import Project
from lib.studio.artist.lean_panel import attachments
from lib.studio.artist.panels import _build_ref_contents
from lib.studio.artist.render_utils import _ref_label, within_limit
from lib.studio.refs.ref_resolver import resolve_panel_refs


def _tmpdir(case):
    path = Path(tempfile.mkdtemp())
    case.addCleanup(shutil.rmtree, path, ignore_errors=True)
    return path


class StableRefOrder(unittest.TestCase):
    def test_the_place_leads_and_the_rest_keep_declared_order(self):
        tmp = _tmpdir(self)
        project = Project(output_dir=tmp, ref_dir=tmp, panels_dir=tmp)
        names = ['Zed', 'Anna', 'Room-View-From-Entrance', 'Mike']
        for n in names:
            Image.new('RGB', (4, 4)).save(tmp / f'{n}.png')
            project.character_images[n] = str(tmp / f'{n}.png')
        panel = {'references': ['Zed', 'Anna', 'Zed', 'Mike'], 'location_references': ['Room-View-From-Entrance']}
        contents, opened = _build_ref_contents(panel, project)
        for img in opened:
            img.close()
        labels = [c for c in contents[1:] if isinstance(c, str)]
        self.assertEqual([l.split('"')[1] for l in labels], ['Room-View-From-Entrance', 'Zed', 'Anna', 'Mike'])

    def test_place_focus_people_props_whatever_the_declared_order(self):
        """Dopusk S8P1: 13 images, the place's view last, behind six weapons: a model that takes 10 never got it."""
        tmp = _tmpdir(self)
        project = Project(output_dir=tmp, ref_dir=tmp, panels_dir=tmp)
        for n, kind in (('Tanto', 'Object'), ('Kaito', 'Character'), ('Hero-Dressed', 'Character'),
                        ('Shore-View-Primary', 'Outdoor'), ('Bike', 'Vehicle')):
            Image.new('RGB', (4, 4)).save(tmp / f'{n}.png')
            (tmp / f'{n}.json').write_text(json.dumps({'type': kind}))
            project.character_images[n] = str(tmp / f'{n}.png')
        panel = {'references': ['Tanto', 'Kaito', 'Bike', 'Hero-Dressed'], 'location_references': ['Shore-View-Primary'],
                 'state': {'actors': [{'name': 'Hero', 'visual_ref': 'Hero-Dressed'}, {'name': 'Kaito'}]},
                 'drama_requirements': {'focus_priority': {'primary_target': 'Hero', 'secondary_target': None}}}
        names = lambda: [r.name for r in resolve_panel_refs(panel, None, project).refs]
        self.assertEqual(names(), ['Shore-View-Primary', 'Hero-Dressed', 'Kaito', 'Tanto', 'Bike'])
        panel['drama_requirements']['focus_priority']['secondary_target'] = 'Bike'  # a thing in focus before bystanders
        self.assertEqual(names(), ['Shore-View-Primary', 'Bike', 'Hero-Dressed', 'Kaito', 'Tanto'])


class WithinLimit(unittest.TestCase):
    SKETCH, PLACE, HERO, TANTO, PRIOR = (Image.new('RGB', (2, 2)) for _ in range(5))
    REFS = [SKETCH, '↑ IMAGE 1 — BLOCKING SKETCH: geometry\n', '# Library',
            PLACE, _ref_label('Shore', 'Outdoor', 'reeds'), HERO, _ref_label('Hero', 'Character', 'a wiry man'),
            TANTO, _ref_label('Tanto', 'Object', 'a short\nblade'), PRIOR, _ref_label('P1', 'PriorShot', 'x', prior_shot=True)]

    def cut(self, limit, taken=0):
        with mock.patch.dict('os.environ', {'AI_IMAGE_MAX_REFS': limit}):
            return within_limit(self.REFS, taken)

    def test_the_tail_goes_and_a_prop_without_its_image_keeps_its_line(self):
        for refs in (self.cut('3'), self.cut('4', taken=1)):  # an edit's source image counts too
            self.assertEqual([r for r in refs if not isinstance(r, str)], [self.SKETCH, self.PLACE, self.HERO])
            self.assertEqual(refs[-1].splitlines()[1:], ['- Tanto — a short blade'])  # the prior shot: nothing to draw
            self.assertFalse(any('PRIOR SHOT' in r for r in refs if isinstance(r, str)))

    def test_within_the_limit_nothing_changes(self):
        self.assertEqual(self.cut('5'), self.REFS)
        self.assertEqual(self.cut(''), self.REFS)

    def test_a_lean_render_numbers_only_what_is_sent(self):
        parts = attachments(self.cut('3'))
        self.assertIn('n="3"', ''.join(p for p in parts if isinstance(p, str)))
        self.assertNotIn('n="4"', ''.join(p for p in parts if isinstance(p, str)))
        self.assertIn('Tanto — a short blade', parts[-2])


class DutchRefTests(unittest.TestCase):
    def test_a_dutch_panel_tilts_location_refs_only(self):
        tmp = _tmpdir(self)
        project = Project(output_dir=tmp, ref_dir=tmp, panels_dir=tmp)
        for n, kind in (('Anna', 'Character'), ('Room-View-From-Entrance', 'Room')):
            img = Image.new('RGB', (90, 160), 'white')
            img.paste((0, 0, 0), (0, 0, 45, 160))  # a vertical edge down the middle
            img.save(tmp / f'{n}.png')
            (tmp / f'{n}.json').write_text(json.dumps({'type': kind}))
            project.character_images[n] = str(tmp / f'{n}.png')
        panel = {'references': ['Anna'], 'location_references': ['Room-View-From-Entrance'],
                 'drama_requirements': {'camera_angle': 'Dutch-angle'}}
        contents, opened = _build_ref_contents(panel, project)
        self.addCleanup(lambda: [img.close() for img in opened])
        room, anna = [c for c in contents if isinstance(c, Image.Image)]
        self.assertEqual(room.size, (90, 160))
        top, bottom = (next(x for x in range(90) if room.getpixel((x, y))[0] > 128) for y in (5, 154))
        self.assertGreater(top, bottom + 10)  # the edge leans: clockwise roll
        self.assertTrue(all(room.getpixel(p)[0] > 128 for p in ((89, 0), (89, 159))))  # no black corners
        self.assertEqual(anna.getpixel((44, 5)), (0, 0, 0))
