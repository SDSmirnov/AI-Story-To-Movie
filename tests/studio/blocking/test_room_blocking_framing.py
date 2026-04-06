"""Room blocking framing behavior."""
import dataclasses
import unittest
from lib.studio.geometry.blocking.annotation import annotate
from lib.studio.geometry.blocking.blocking import Camera
from lib.studio.geometry.blocking.camera_rig import _faces
from lib.studio.geometry.blocking.in_frame import _covered, _peeks
from lib.studio.geometry.blocking.lens_clearance import _clear_view, _unblock
from lib.studio.geometry.blocking.mannequins import _head
from lib.studio.geometry.positions.positions import Pose
from lib.studio.geometry.blocking.people_lines import actor_lines
from lib.studio.geometry.blocking.room_blocking import _derived_framing, _required, panel_blocking
from lib.studio.geometry.blocking.prompt_block import blocking_block
from lib.studio.screenwriter.enforce import show_focus
from tests.support import LIVING, ROOM_VIEWS, on, placement_actor as actor, placement_panel as panel


LIVING_REFS = {f'Living-{v}': {'type': 'Room', **({'anchor_points': LIVING} if v == 'View-From-Entrance' else {})}
               for v in ROOM_VIEWS}


PARK = {'room_m': [14, 13], 'objects': [], 'zones': [{'id': 'path', 'x': 0.43, 'y': 0.15}]}


class MustShowTests(unittest.TestCase):
    def test_a_close_shot_widens_until_whom_it_must_show_is_in_it(self):
        """S3P8: an ECU of Martin in his father's hug, must_show Father, left the father out of frame."""
        p = panel(on('Martin', 'oatmeal-sofa', gaze='[sofa-front-zone]'),
                  actor('Father', relation='beside', target='Martin', distance=0.45, posture='seated', gaze='Martin'),
                  ref='Living-View-From-Right-Wall', scale='ECU',
                  drama_requirements={'shot_scale': 'ECU', 'camera_angle': 'Eye-level',
                                      'focus_priority': {'primary_target': 'Martin'}})
        p['state']['must_show'] = ['Father']
        b = panel_blocking(p, None, LIVING_REFS.get, '16:9')
        self.assertIn('Father', b.framed)
        self.assertIn(b.scale, ('CU', 'MCU', 'MS'))


class ReactionPartnerTests(unittest.TestCase):
    def pivot(self, **state):
        p = panel(on('Martin', 'oatmeal-sofa', gaze='Father'),
                  actor('Father', relation='in-front-of', target='Martin', distance=1.0, gaze='Martin'),
                  ref='Living-View-From-Right-Wall', scale='ECU',
                  camera_position='Martin in profile facing Father',
                  drama_requirements={'shot_scale': 'ECU', 'camera_angle': 'Eye-level',
                                      'focus_priority': {'primary_target': 'Martin', 'secondary_target': 'Father'}})
        p['state'].update(state)
        return p

    def test_an_ecu_is_not_widened_for_whom_its_subject_reacts_to(self):
        """Billionaire S3P7: the pivot's ECU, its partner 1 m off the secondary target, became P8's two-shot."""
        b = panel_blocking(self.pivot(must_show=[]), None, LIVING_REFS.get, '9:16')
        self.assertEqual(b.scale, 'ECU')
        self.assertIn('Martin', b.framed)

    def test_an_ecu_sees_the_face_though_the_turn_loses_the_partner(self):
        b = panel_blocking(self.pivot(must_show=[]), None, LIVING_REFS.get, '9:16')
        self.assertEqual(_faces(b.camera, b.poses, ['Martin'], b.room_m), 1)

    def test_a_partner_just_behind_the_lens_does_not_turn_it_off_the_face(self):
        """Billionaire S3P7: partners 0.7 m apart, the ECU's lens between them went round to an ear."""
        poses = {'Ann': Pose(0.5, 0.5, 180.0, 'standing', None, 'text'), 'Bob': Pose(0.5, 0.57, 0.0, 'standing', None, 'text')}
        room = (10.0, 10.0)
        head = _head(poses['Ann'], room)
        pos = _clear_view(5.0, 5.41, 1.6, (0.0, -1.0), poses, room, 'Ann', True, target=head)
        self.assertEqual(_unblock(pos, head, poses, room, 3.0, 'Ann', 0.3), pos)
        self.assertAlmostEqual(pos[0], 5.0)
        self.assertTrue(5.3 <= pos[1] <= 5.41)

    def test_required_is_the_primary_focus_and_must_show(self):
        self.assertEqual(_required(self.pivot(must_show=[])), {'Martin'})
        self.assertEqual(_required(self.pivot(must_show=['Father'])), {'Martin', 'Father'})
        self.assertEqual(_required(self.pivot(must_show=['Father'], must_hide=['Father'])), {'Martin'})


class PeekTests(unittest.TestCase):
    """CRAB S2P3: Guo's back stood out past Chen's head, and Guo left the sketch, the text and the references."""
    ROOM = (10.0, 10.0)

    LENS = Camera((5, 3.6, 1.6), (5, 5, 1.55), 40, 23)

    def poses(self, aside, back):
        return {'Ann': Pose(0.5, 0.5, 0, 'standing', None, 'text'),
                'Bob': Pose(0.5 + aside / 10, 0.5 + back / 10, 0, 'standing', None, 'text', looks_at='Ann')}

    def framed(self, aside, back, hide=frozenset(), lens=LENS, **panel):
        poses, shot = self.poses(aside, back), (lens, None, None, None)
        self.assertTrue(_covered(shot[0], 'Bob', poses, self.ROOM))
        return _derived_framing(panel, shot, poses, self.ROOM, frozenset({'Ann'}), hide, 'View-From-Entrance')

    def test_a_covered_head_leaves_in_frame_a_body_that_shows_past_the_other(self):
        self.assertEqual(self.framed(0.1, 0.4), {'Ann', 'Bob'})
        self.assertEqual(self.framed(0.1, 0.4, hide=frozenset({'Bob'})), {'Ann'})

    def test_a_portrait_ecu_keeps_its_focus_alone(self):
        tall = dataclasses.replace(self.LENS, hfov=23, vfov=40)
        self.assertEqual(self.framed(0.1, 0.4, lens=tall, scale='ECU'), {'Ann'})
        self.assertEqual(self.framed(0.1, 0.4, lens=tall, scale='CU'), {'Ann', 'Bob'})
        self.assertEqual(self.framed(0.1, 0.4, scale='ECU'), {'Ann', 'Bob'})

    def test_the_text_says_only_what_shows_past_the_other_is_drawn(self):
        b = panel_blocking(panel(actor('Ann', 'path'), ref='Park-View-Primary'), None, {
            'Park-View-Primary': {'type': 'Outdoor', 'anchor_points': PARK}}.get, '16:9')
        for back in (0.4, 0.8):  # close behind, no 'directly behind' says it
            ann, bob = actor_lines(dataclasses.replace(b, camera=self.LENS, poses=self.poses(0.1, back), room_m=self.ROOM,
                                                       hidden=frozenset()))
            self.assertIn('Ann covers their head: only what shows past Ann is drawn', bob)
            self.assertNotIn('covers their head', ann)
            self.assertNotIn('eyeline', bob)  # no eyes to see

    def test_only_a_drawn_body_covers_and_a_group_is_no_single_head(self):
        b = panel_blocking(panel(actor('Ann', 'path'), ref='Park-View-Primary'), None, {
            'Park-View-Primary': {'type': 'Outdoor', 'anchor_points': PARK}}.get, '16:9')
        poses = self.poses(0.1, 0.8)
        crowd = poses | {'Bob': dataclasses.replace(poses['Bob'], company=((0.6, 0.6, 0.0),))}
        for people, hidden in ((poses, {'Ann'}), (crowd, ())):
            lines = actor_lines(dataclasses.replace(b, camera=self.LENS, poses=people, room_m=self.ROOM, hidden=frozenset(hidden)))
            self.assertNotIn('covers their head', lines[-1])

    def test_a_ring_that_opens_for_the_lens_covers_nobody(self):
        poses = self.poses(0, 1)
        ring = dataclasses.replace(poses['Ann'], company=((0.5, 0.8, 180.0),))
        self.assertTrue(ring.surrounds)
        self.assertFalse(_peeks(self.LENS, 'Bob', poses, self.ROOM))
        self.assertTrue(_peeks(self.LENS, 'Bob', poses | {'Ann': ring}, self.ROOM))

    def test_a_sliver_behind_another_is_nobody(self):
        self.assertEqual(self.framed(0, 1), {'Ann'})
        self.assertEqual(self.framed(0.1, 2.5), {'Ann'})


class HiddenBehindTests(unittest.TestCase):
    def view(self, *walls):
        hall = {'room_m': [8, 12], 'room_height_m': 3, 'objects': [*walls], 'zones': [
            {'id': 'front-spot', 'x': 0.3, 'y': 0.4}, {'id': 'back-spot', 'x': 0.6, 'y': 0.8}]}
        refs = {f'Hall-{v}': {'type': 'Room', **({'anchor_points': hall} if v == 'View-From-Entrance' else {})}
                for v in ROOM_VIEWS}
        p = panel(actor('Ann', 'front-spot'), actor('Max', 'back-spot', in_frame=False), ref='Hall-View-From-Entrance',
                  scale='WS', drama_requirements={'shot_scale': 'WS', 'focus_priority': {'primary_target': 'Ann'}})
        p['state']['must_hide'] = ['Max']
        return panel_blocking(p, None, refs.get, '16:9').suffix

    def test_a_wall_before_a_hidden_person_keeps_the_view(self):
        self.assertNotEqual(self.view(), 'View-From-Entrance')
        self.assertEqual(self.view({'id': 'partition', 'label': 'Partition wall', 'category': 'panel', 'placement': 'floor',
                                    'x': 0.6, 'y': 0.65, 'width_x': 0.4, 'depth_y': 0.02, 'height_m': 2.6}), 'View-From-Entrance')


class HiddenFocusTests(unittest.TestCase):
    def shot(self, *hide):
        p = panel(on('Martin', 'oatmeal-sofa'), on('Father', 'oatmeal-sofa'), ref='Living-View-From-Entrance', scale='WS',
                  drama_requirements={'shot_scale': 'WS', 'focus_priority': {
                      'primary_target': 'Martin', 'secondary_target': 'Father'}})
        p['state'] |= {'must_show': [], 'must_hide': list(hide)}
        return p

    def notes(self, p):
        return [n for *_, n in annotate([{'scene_id': 1, 'panels': [p]}], LIVING_REFS.get, '16:9')['notes'] if 'no camera' in n]

    def test_a_shot_with_its_subject_hidden_is_noted(self):
        p = self.shot('Martin', 'Father')
        self.assertEqual(self.notes(p), ['no camera, no sketch for Martin, Father: must_hide has Martin, Father'])
        self.assertNotIn('camera_hfov', p)

    def test_the_focus_leaves_must_hide_and_the_shot_has_a_camera(self):
        p = self.shot('Martin', 'Father')
        show_focus({'panels': [p]}, {'panels': [p]})
        self.assertEqual(p['state']['must_hide'], ['Father'])
        self.assertEqual(self.notes(p), [])
        self.assertIn('camera_hfov', p)

    def test_anyone_else_stays_hidden(self):
        p = self.shot('Father')
        show_focus({'panels': [p]}, {'panels': [p]})
        self.assertEqual(p['state']['must_hide'], ['Father'])


class CloseHeightTests(unittest.TestCase):
    def test_a_named_close_camera_takes_its_height_from_the_seated_eye(self):
        """S3P8: a named Eye-level CU of a seated boy stood at 1.55 m and looked down."""
        p = panel(on('Martin', 'oatmeal-sofa', gaze='[sofa-front-zone]'), ref='Living-View-From-Right-Wall',
                  scale='CU', camera_position='at sofa-front-zone, looking at Martin on oatmeal-sofa',
                  drama_requirements={'shot_scale': 'CU', 'camera_angle': 'Eye-level',
                                      'focus_priority': {'primary_target': 'Martin'}})
        b = panel_blocking(p, None, LIVING_REFS.get, '16:9')
        self.assertAlmostEqual(b.camera.position[2], b.camera.target[2], delta=0.1)


class HandsTests(unittest.TestCase):
    def test_a_shot_held_on_fingers_aims_at_the_lap_and_draws_no_face(self):
        """S1P4: 'Hold tightly on Martin's fingers twisting the bedsheet' aimed at his head and read as a face."""
        p = panel(on('Martin', 'oatmeal-sofa', gaze='[sofa-front-zone]'), ref='Living-View-From-Right-Wall',
                  scale='ECU', drama_requirements={
                      'shot_scale': 'ECU', 'focus_priority': {'primary_target': 'Martin'},
                      'movement_intent': {'target_trajectory': "Hold tightly on Martin's fingers twisting the cushion"}})
        b = panel_blocking(p, None, LIVING_REFS.get, '16:9')
        self.assertEqual(b.scale, 'HANDS')
        self.assertLess(b.camera.target[2], 0.9)
        text = blocking_block(b)
        self.assertIn('extreme close-up of the hands', text)
        self.assertIn('no face', text)
        self.assertEqual(b.grips, ())

    def test_hands_filmed_from_behind_are_drawn_at_their_work(self):
        """Dopusk S8P4: over Bob's shoulder at the fuse panel the sketch showed his back and no hands."""
        p = panel(on('Martin', 'oatmeal-sofa'), ref='Living-View-From-Right-Wall', scale='ECU', camera_side='rear', drama_requirements={
            'shot_scale': 'ECU', 'focus_priority': {'primary_target': "Martin's hands"}})
        b = panel_blocking(p, None, LIVING_REFS.get, '16:9')
        self.assertEqual([(who, h.kind) for who, h in b.grips], [('Martin', 'hands')])

    def test_a_face_target_keeps_the_face(self):
        p = panel(on('Martin', 'oatmeal-sofa'), ref='Living-View-From-Right-Wall', scale='ECU', drama_requirements={
            'shot_scale': 'ECU', 'focus_priority': {'primary_target': "Martin's eyes"},
            'movement_intent': {'target_trajectory': 'Hold on his eyes, then on his hands'}})
        self.assertEqual(panel_blocking(p, None, LIVING_REFS.get, '16:9').scale, 'ECU')


class GroupShotTests(unittest.TestCase):
    def test_an_outdoor_group_ms_backs_off_past_the_edge_to_hold_them(self):
        """S2P4: the Park MS stood 1.2 m off inside the edge with the MS lens; Gang-Boy and the Gang fell off both
        edges and the view was turned to the Opposite one."""
        refs = {f'Park-{v}': {'type': 'Outdoor', **({'anchor_points': PARK} if v == 'View-Primary' else {})}
                for v in ('View-Primary', 'View-Opposite', 'View-Ortho-Primary', 'View-Ortho-Opposite')}
        p = panel(actor('Martin', 'path', gaze='Gang-Boy'),
                  actor('Gang', relation='left-of', target='Martin', distance=0.7, gaze='Gang-Boy'),
                  actor('Gang-Boy', relation='right-of', target='Martin', distance=1.2, gaze='Martin'),
                  ref='Park-View-Primary', scale='MS',
                  drama_requirements={'shot_scale': 'MS', 'focus_priority': {'primary_target': 'Gang-Boy'}})
        p['state']['must_show'] = ['Martin', 'Gang']
        b = panel_blocking(p, None, refs.get, '16:9')
        self.assertEqual(b.suffix, 'View-Primary')
        self.assertEqual(b.framed, {'Martin', 'Gang', 'Gang-Boy'})
        self.assertLess(b.camera.position[1], 0)  # on the open ground before the place's edge
