"""What a still must show: an asked profile, held props, what the motion needs, how high the lens is."""
import unittest

from lib.studio.geometry.blocking.camera_rig import _back_to
from lib.studio.geometry.blocking.panel_props import held_props
from lib.studio.geometry.blocking.prompt_block import blocking_block
from lib.studio.geometry.blocking.room_blocking import panel_blocking
from lib.studio.geometry.rooms.room_geometry import rebased

VIEWS = ('View-Primary', 'View-Opposite', 'View-Ortho-Primary', 'View-Ortho-Opposite')
YARD = rebased({'room_m': [40, 60], 'room_height_m': 12, 'objects': [
    {'id': 'far-wall', 'x': 0.5, 'y': 0.97, 'z': 0, 'width_x': 0.9, 'depth_y': 0.03, 'height_m': 5, 'placement': 'floor'},
    {'id': 'slab-rocks', 'label': 'jagged rock slabs', 'x': 0.5, 'y': 0.8, 'z': 0, 'width_x': 0.1, 'depth_y': 0.04,
     'height_m': 2.2, 'placement': 'floor'}],
    'zones': [{'id': 'center-zone', 'x': 0.5, 'y': 0.5}, {'id': 'side-zone', 'x': 0.2, 'y': 0.3}]})
RIFLE = {'name': 'Rifle', 'state': 'held', 'position': "held by Ned, stock at his cheek, aimed at [far-wall]"}


def block(scale='CU', side='any', views=VIEWS, props=(), motion='', position='Ned at center-zone', **needs):
    refs = {f'Yard-{v}': {'type': 'Outdoor', **({'anchor_points': YARD} if v == 'View-Primary' else {})} for v in views}
    ned = {'name': 'Ned', 'visual_ref': 'Ned', 'in_frame': True, 'position': 'standing at [center-zone]', 'pose': 'standing',
           'gaze_target': '[far-wall]', 'placement': {'anchor': 'center-zone', 'relation': 'at', 'posture': 'standing'}}
    return panel_blocking({'panel_index': 1, 'location_references': ['Yard-View-Primary'], 'scale': scale, 'camera_side': side,
                           'camera_position': position, 'camera_anchor': '', 'motion_prompt': motion,
                           'drama_requirements': {'shot_scale': scale, 'focus_priority': {'primary_target': 'Ned'}, **needs},
                           'state': {'actors': [ned], 'props': list(props)}}, None, refs.get, '16:9')


class ProfileTests(unittest.TestCase):
    def test_an_asked_profile_is_filmed_from_the_side_not_the_front(self):
        """Unforgiven-v3 S1P9: Ned at his rifle was filmed down its barrel."""
        b = block(side='profile', position='Ned in profile')
        self.assertIn(b.suffix, ('View-Ortho-Primary', 'View-Ortho-Opposite'))
        self.assertFalse(_back_to(b.camera, b.poses['Ned'], b.room_m))
        self.assertEqual(b.turned, 'does not see Ned in profile')

    def test_with_no_side_view_it_turns_to_the_face(self):
        b = block(side='profile', position='Ned in profile', views=VIEWS[:2])
        self.assertEqual((b.suffix, b.turned), ('View-Opposite', "does not see Ned's face"))


class HeldPropTests(unittest.TestCase):
    def test_the_holders_line_names_what_the_mannequin_cannot_hold(self):
        text = blocking_block(block(props=[RIFLE]))
        self.assertIn('in their hands, draw it: Rifle (held by Ned, stock at his cheek', text)

    def test_a_close_shot_leaves_out_what_is_held_low(self):
        low = {'name': 'Cup', 'state': 'held', 'position': "in Ned's right hand at his hip"}
        self.assertNotIn('Cup', blocking_block(block(props=[low])))
        self.assertIn('Cup', blocking_block(block('MS', props=[low])))

    def test_a_worn_thing_is_not_in_the_hands(self):
        for text in ("on Ned's left wrist", "worn on Ned's face", "clipped to Ned's shoulder strap"):
            state = {'actors': [{'name': 'Ned'}], 'props': [{'name': 'Watch', 'position': text}]}
            self.assertEqual(held_props({'state': state}, {}), (), text)


class NeededTests(unittest.TestCase):
    def test_what_the_motion_goes_to_is_in_the_inventory(self):
        """Unforgiven-v3 S1P5: the cowboys had no rocks to dive behind."""
        rear = dict(scale='WS', position='Ned from behind', side='rear')
        self.assertNotIn('[slab-rocks]', blocking_block(block(**rear)).partition('Frame inventory')[2])
        self.assertIn('[slab-rocks]', blocking_block(block(motion='Ned runs to [slab-rocks].', **rear)).partition('Frame inventory')[2])


class LensHeightTests(unittest.TestCase):
    def test_a_tilted_lens_says_how_high_and_how_steep(self):
        """Unforgiven-v3 S1P11: a shot from 12 m up was rendered at eye level, with a sky."""
        text = blocking_block(block('WS', camera_angle='High-angle'))
        self.assertRegex(text, r'Lens height: \d+\.\d m above the ground they are on, looking \d+° down')
        self.assertNotIn('Lens height', blocking_block(block('WS')))
