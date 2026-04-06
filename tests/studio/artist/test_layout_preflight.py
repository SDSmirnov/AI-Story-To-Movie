"""People in a place without anchors get no sketch and no camera: the run stops before the first panel is paid for."""
import unittest

from lib.core.project import Project
from lib.studio.artist.render_utils import require_layouts, unlaid_places

ANCHORS = {'room_m': [10, 8], 'station': [0.5, 0.0], 'objects': [{'id': 'wall', 'label': 'stone wall', 'x': 0.5, 'y': 0.95, 'width_x': 0.9,
           'depth_y': 0.05, 'height_m': 3}], 'zones': [{'id': 'yard-middle', 'x': 0.5, 'y': 0.5}]}


class LayoutPreflightTests(unittest.TestCase):
    def setUp(self):
        self.project = Project()
        self.project.character_info = {'Yard-View-Primary': {'type': 'Outdoor', 'anchor_points': ANCHORS},
                                       'Strait-View-Primary': {'type': 'Outdoor', 'ground': False}, 'Ann': {'type': 'Character'}}

    def scenes(self, place, in_frame=True):
        actor = {'name': 'Ann', 'in_frame': in_frame, 'position': 'at [yard-middle]', 'pose': 'standing',
                 'placement': {'anchor': 'yard-middle', 'relation': 'at', 'posture': 'standing'}}
        return [{'scene_id': 1, 'panels': [{'panel_index': 1, 'scale': 'MS', 'location_references': [f'{place}-View-Primary'],
                                            'references': ['Ann'], 'state': {'place': place, 'actors': [actor]}}]}]

    def test_people_in_open_water_without_anchors_stop_the_run(self):
        self.assertEqual(unlaid_places(self.scenes('Strait'), self.project, '16:9'), {'Strait': ['S1P1']})
        with self.assertRaises(SystemExit) as stop:
            require_layouts(self.scenes('Strait'), self.project, '16:9')
        self.assertEqual(stop.exception.code, 2)
        require_layouts(self.scenes('Strait'), self.project, '16:9', allowed=True)

    def test_a_car_has_no_room_plan_to_make(self):
        self.project.character_info['Taxi-Exterior'] = {'type': 'Vehicle', 'visual_desc': 'a yellow sedan'}
        scenes = self.scenes('Taxi')
        scenes[0]['panels'][0]['location_references'] = ['Taxi-Exterior']
        self.assertEqual(unlaid_places(scenes, self.project, '16:9'), {})

    def test_an_anchored_place_or_an_empty_frame_goes_on(self):
        for scenes in (self.scenes('Yard'), self.scenes('Strait', in_frame=False)):
            self.assertEqual(unlaid_places(scenes, self.project, '16:9'), {})
