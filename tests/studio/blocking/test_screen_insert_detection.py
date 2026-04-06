"""Screen insert detection behavior."""
import unittest
from lib.studio.geometry.blocking import blocking


class ScreenInsertTests(unittest.TestCase):
    def test_an_object_showing_its_base_is_no_screen(self):
        lighter = {'name': 'Cigarette-Lighter', 'position': "in Janet's right hand, base showing .38 bore"}
        self.assertFalse(blocking._shows_content(lighter))
        self.assertTrue(blocking._shows_content({'name': 'Tablet', 'prop_change': 'screen showing 03-12'}))
        self.assertTrue(blocking._shows_content({'name': 'Ekran-Chenya', 'position': 'displaying a map'}))

    def test_a_face_asked_for_from_the_front_is_no_insert_of_the_screen_they_read(self):
        """Dopusk S11P1: 'Dzhoshua from the front' at the terminal was filmed over his shoulder, his head cut off."""
        def shot(side, primary='Ann'):
            return {'scale': 'CU', 'camera_side': side, 'drama_requirements': {
                'shot_scale': 'CU', 'composition_style': 'Over-the-shoulder',
                'focus_priority': {'primary_target': primary, 'secondary_target': 'computer terminal'}}}
        self.assertIsNone(blocking.screen_device(shot('front')))
        self.assertEqual(blocking.screen_device(shot('rear')), 'computer terminal')
        self.assertEqual(blocking.screen_device(shot('front', 'computer terminal')), 'computer terminal')
