"""AI_PANEL_PROMPT=lean: the style minus what a single panel does not use or what contradicts its blocking."""
import unittest

from lib.studio.artist.lean_panel import attachments, lean_preamble, lean_prompt, of_place

PREAMBLE = """# Visual Style Template
## Format Specification
FORMAT: Single 2K portrait grid (9 panel-pairs), 9:16
RESOLUTION: 2K — 2048 × 3640 px master frame
## Rendering Style
STYLE: Photorealistic Cinematic.
CAMERA: Sony VENICE 2
LENS: Zeiss Supreme Prime set — 35mm, 50mm, 85mm
## Camera Grammar (9:16 Vertical)
EYELINE — placed at 40–45% of frame height.
## Composition Rules
1. Rule of thirds.
## Real-world anchor
- **Analog**: Present-day Moscow.
- **Evidence**: «— Как тебе ночная Москва?»
## Screenplay instructions
- When in Maybach, Viktor sits right to driver
## Composition Style
cinematic_fpov
## Protagonist
- Name: Alisa
"""


class LeanPreambleTests(unittest.TestCase):
    def test_drops_what_a_single_panel_overrides(self):
        lean = lean_preamble(PREAMBLE, blocked=False)
        for gone in ('FORMAT:', 'RESOLUTION:', 'Evidence', 'Viktor', 'cinematic_fpov', 'Protagonist'):
            self.assertNotIn(gone, lean)
        for kept in ('STYLE: Photorealistic', 'Present-day Moscow', 'CAMERA: Sony', 'LENS: Zeiss', 'EYELINE'):
            self.assertIn(kept, lean)

    def test_a_blocked_panel_also_drops_camera_lens_and_composition(self):
        lean = lean_preamble(PREAMBLE, blocked=True)
        for gone in ('CAMERA: Sony', 'LENS: Zeiss', 'EYELINE', 'Rule of thirds'):
            self.assertNotIn(gone, lean)
        self.assertIn('STYLE: Photorealistic', lean)

    def test_close_up_sections_stay_only_at_their_scale(self):
        text = '## Extreme Close-Up (ECU) Protocol\npores\n## Foreground Faces\ncatchlight'
        self.assertEqual(lean_preamble(text, True, 'WS'), '')
        self.assertNotIn('pores', lean_preamble(text, True, 'CU'))
        self.assertIn('catchlight', lean_preamble(text, True, 'CU'))
        self.assertIn('pores', lean_preamble(text, True, 'ECU'))

    def test_colours_of_a_kind_of_place_are_dropped_with_the_line_that_points_at_them(self):
        text = ('## Foreground Faces\n- **Color grade**: location-keyed signature below.\n- **Eyes**: catchlight\n'
                '## Location Color Signatures (use the matching one)\n**EXTERIOR**:\n- neon\n## Technical\ngrain')
        self.assertEqual(lean_preamble(text, True, 'CU'), '## Foreground Faces\n- **Eyes**: catchlight\n## Technical\ngrain')


class LeanPromptTests(unittest.TestCase):
    SCENE = {'location': 'Canyon', 'camera_master': 'Canyon: deep blue sky; Boulders: 85mm',
             'lighting_master': 'Canyon: harsh noon; Boulders: open shade'}
    PANEL = {'panel_index': 6, 'lights_and_camera': 'CU, low-angle, 55mm, deep focus, slow rack focus',
             'drama_requirements': {'shot_scale': 'CU'},
             'state': {'place': 'Canyon', 'actors': [
                 {'name': 'Davey', 'visual_ref': 'Davey-Pinned', 'in_frame': True},
                 {'name': 'Slim', 'visual_ref': 'Slim-Old', 'in_frame': False}]}}
    VISUAL = 'CU 55mm low-angle cam@ground\nDavey-Pinned: lying\nLIGHT: sun behind camera, hard, warm'
    BLOCK = "ROOM BLOCKING — AUTHORITATIVE\nLens height: looking 26° down\nSUN: 65° above the horizon\n- Davey: Davey's leg"

    def prompt(self, context):
        return lean_prompt(self.SCENE, self.PANEL, {'style': 'STYLE: Western', 'setting': '## Setting\n1881'}, task='One image.',
                           facts='', actors='', visual=self.VISUAL, disposition='', context=context)

    def test_the_blocks_are_tagged_and_the_panel_comes_before_the_style(self):
        prompt = self.prompt(self.BLOCK)
        at = [prompt.index(f'<{tag}>') for tag in ('task', 'panel', 'light', 'blocking', 'rules', 'style', 'setting')]
        self.assertEqual(at, sorted(at))
        self.assertTrue(all(f'</{tag}>' in prompt for tag in ('task', 'panel', 'light', 'blocking', 'rules', 'style', 'setting')))

    def test_a_blocked_panel_takes_camera_and_sun_from_the_block_alone(self):
        prompt = self.prompt(self.BLOCK)
        for gone in ('low-angle', '55mm', 'blue sky', 'sun behind camera', 'open shade', 'rack focus'):
            self.assertNotIn(gone, prompt)
        for kept in ('LIGHT: hard, warm', 'harsh noon', 'deep focus', 'SUN: 65°'):
            self.assertIn(kept, prompt)

    def test_an_unblocked_panel_keeps_its_own_camera_and_light(self):
        prompt = self.prompt('CAMERA SETUP:')
        for kept in ('low-angle', '55mm', 'blue sky', 'sun behind camera', '<place>\nCAMERA SETUP:'):
            self.assertIn(kept, prompt)
        self.assertNotIn('open shade', prompt)

    def test_a_person_has_their_reference_name_everywhere(self):
        self.assertIn("- Davey-Pinned: Davey-Pinned's leg", self.prompt(self.BLOCK))

    def test_two_people_of_one_reference_keep_their_own_names(self):
        panel = {'panel_index': 1, 'state': {'actors': [{'name': 'Guard', 'in_frame': True},
                                                        {'name': 'Guard-2', 'visual_ref': 'Guard', 'in_frame': True}]}}
        prompt = lean_prompt(self.SCENE, panel, {}, task='t', facts='', actors='', visual='', disposition='',
                             context='ROOM BLOCKING\n- Guard: left\n- Guard-2: right')
        self.assertIn('- Guard: left\n- Guard-2: right', prompt)

    def test_a_scene_light_loses_the_sun_direction_the_block_overrides(self):
        scene = {'location': 'Canyon', 'lighting_master': 'Hard warm sun from behind the camera at 40° elevation, fill 1:2, '
                                                          'crisp shadows falling toward frame-left; cab interior in shade.'}
        lit = lambda context: lean_prompt(scene, self.PANEL, {}, task='t', facts='', actors='', visual=self.VISUAL,
                                          disposition='', context=context).split('<light>\n')[1].split('\n')[0]
        self.assertEqual(lit(self.BLOCK), 'fill 1:2, cab interior in shade.')
        self.assertEqual(lit('ROOM BLOCKING — indoors, no sun line'), scene['lighting_master'])

    def test_a_master_that_names_no_place_stays_whole(self):
        self.assertEqual(of_place('Amber dome light; cold rim.', 'Canyon'), 'Amber dome light; cold rim.')


class AttachmentTests(unittest.TestCase):
    def test_each_image_is_followed_by_its_numbered_note(self):
        a, b = object(), object()
        out = attachments([a, '↑ IMAGE 1 — BLOCKING SKETCH: geometry', '# Library', b, '↑ CHARACTER: "Anna" — face', 'STEPS: 1.'])
        self.assertIs(out[1], a)
        self.assertEqual(out[2], '<attachment n="1" role="blocking sketch">\ngeometry\n</attachment>')
        self.assertIs(out[3], b)
        self.assertEqual(out[4], '<attachment n="2" role="character">\n"Anna" — face\n</attachment>')
        self.assertEqual(out[5:], ['<instructions>\nSTEPS: 1.\n</instructions>', '</attachments>'])

    def test_no_images_no_block(self):
        self.assertEqual(attachments([]), [])
