"""An over-the-shoulder shot in a 9:16 strip: the shoulder is really in the frame, or the shot is a single that still
sees the face (Sevens.07 S5P6: a CU 13° wide with its partner's shoulder 24° off the axis)."""
import dataclasses
import math
import unittest
from types import SimpleNamespace

from lib.studio.geometry.blocking.annotation import annotate
from lib.studio.geometry.blocking.blocking import Camera, eyeline
from lib.studio.geometry.blocking.camera_rig import _back_to, _faces, panel_camera
from lib.studio.geometry.blocking.in_frame import _EDGE_MIN_AREA, _edge_of_frame, _edge_share, _heads, _seen
from lib.studio.geometry.blocking.panel_checks import RETAKE, camera_notes, repeated_mounts, repeated_setups
from lib.studio.geometry.blocking.room_blocking import panel_blocking
from lib.studio.geometry.positions.positions import Pose
from tests.support import CAFE_ANCHORS as ANCHORS, CAFE_REFS as REFS, blocking_actor as actor, blocking_panel as panel

ROOM_M = tuple(ANCHORS['room_m'])


def pair(gap):
    """Ann and Max face to face across the entrance view, `gap` metres apart."""
    w, x = ROOM_M[0], 0.5
    return {'Ann': Pose(x - gap / 2 / w, 0.5, 90, 'standing', None, 'placement'),
            'Max': Pose(x + gap / 2 / w, 0.5, 270, 'standing', None, 'placement')}


def over(gap):
    """Max nearer the entrance lens, facing Ann, `gap` metres deeper."""
    return {'Ann': Pose(0.5, 0.5 + gap / 2 / ROOM_M[1], 0, 'standing', None, 'placement'),
            'Max': Pose(0.5, 0.5 - gap / 2 / ROOM_M[1], 180, 'standing', None, 'placement')}


def talk(scale, subject='Ann', **kw):
    drama = {'focus_priority': {'primary_target': subject}, 'composition_style': 'Over-the-shoulder', **kw}
    return panel(actor('Ann', '', gaze_target='Max'), actor('Max', '', gaze_target='Ann'), scale=scale,
                 drama_requirements=drama)


class VerticalShoulderTests(unittest.TestCase):
    def test_a_named_partner_covers_a_real_share_of_the_strip(self):
        for scale in ('MCU', 'CU'):
            for gap in (0.8, 1.2, 1.8, 2.1):  # a CU over the last two needs the lens stepped back (_OTS_STEPS)
                poses = over(gap)
                camera, _, _, ots = panel_camera(talk(scale), 'View-From-Entrance', poses, ROOM_M, 3.0, (9, 16), ANCHORS)
                with self.subTest(scale=scale, gap=gap):
                    self.assertEqual(ots, 'Max')
                    self.assertTrue(_faces(camera, poses, ['Ann'], ROOM_M))
                    self.assertGreaterEqual(_edge_share(camera, poses['Max'], ROOM_M)[0], _EDGE_MIN_AREA)

    def test_a_sliver_is_out_of_frame(self):
        poses = pair(1.2)
        (ax, ay), (mx, my) = (poses[n].metres(ROOM_M) for n in ('Ann', 'Max'))
        shares = []
        for deg in range(0, 60, 2):  # the lens pans off Max
            a = math.atan2(mx - ax, 2.5) + math.radians(deg)
            camera = Camera((ax, ay - 2.5, 1.5), (ax + math.sin(a), ay - 2.5 + math.cos(a), 1.5), 25.0, 43.0)
            share, _ = _edge_share(camera, poses['Max'], ROOM_M)
            shares.append(share)
            if 0 < share < _EDGE_MIN_AREA:
                self.assertFalse(_edge_of_frame(camera, poses['Max'], ROOM_M), deg)
        self.assertTrue(any(0 < s < _EDGE_MIN_AREA for s in shares))
        self.assertEqual(shares[-1], 0)


class TieTests(unittest.TestCase):
    def test_two_who_look_at_each_other_down_the_lens_look_opposite_ways(self):
        """Billionaire S3P7: the lens on the speakers' own line sent both eyelines to one side."""
        ann, max_, line = (0.0, 0.0, 1.6), (2.0, 0.0, 1.6), (0.0, -1.0)
        on_ann = eyeline(Camera((3.0, 0.0, 1.6), ann, 30.0, 50.0), ann, max_, 0, 'Max', line)
        on_max = eyeline(Camera((-1.0, 0.0, 1.6), max_, 30.0, 50.0), max_, ann, 0, 'Ann', line)
        side = lambda text: 'right' if 'right' in text else 'left' if 'left' in text else text
        self.assertEqual({side(on_ann), side(on_max)}, {'left', 'right'})


class TwoShotTests(unittest.TestCase):
    def test_the_one_it_is_about_does_not_show_their_back(self):
        """Sevens.07 S2P11: the two-shot looked over the speaker's back."""
        p = panel(actor('Ann', 'standing at the [long-sofa]', gaze_target='Max'),
                  actor('Max', 'standing in front of Ann', gaze_target='Ann'), scale='MS',
                  drama_requirements={'focus_priority': {'primary_target': 'Ann'}})
        for view in ('View-From-Entrance', 'View-To-Entrance', 'View-From-Left-Wall', 'View-From-Right-Wall'):
            b = panel_blocking({**p, 'location_references': [f'Cafe-{view}']}, None, REFS.get, '9:16')
            if b and not b.ots and {'Ann', 'Max'} <= b.framed:
                self.assertFalse(_back_to(b.camera, b.poses['Ann'], b.room_m), view)


class CameraNoteTests(unittest.TestCase):
    def _blocking(self, **kw):
        p = {**panel(actor('Ann', 'standing at the [long-sofa]'), scale='MCU',
                     drama_requirements={'focus_priority': {'primary_target': 'Ann'}, **kw}), 'panel_index': 1}
        return p, panel_blocking(p, None, REFS.get, '9:16')

    def test_a_high_angle_under_its_subject_is_noted(self):
        p, b = self._blocking(camera_angle='High-angle')
        self.assertEqual(camera_notes(p, b), [])
        x, y, z = b.camera.position
        low = dataclasses.replace(b, camera=dataclasses.replace(b.camera, position=(x, y, 0.4)))
        self.assertIn('below', camera_notes(p, low)[0])

    def test_a_lens_left_in_a_thing_of_the_place_is_noted(self):
        p, b = self._blocking()
        sofa = next(o for o in b.anchors["objects"] if o["id"] == "long-sofa")
        at = (sofa["x"] * b.room_m[0], sofa["y"] * b.room_m[1], 0.3)
        shut_in = dataclasses.replace(b, camera=dataclasses.replace(b.camera, position=at))
        self.assertIn("stands in [long-sofa]", " | ".join(camera_notes(p, shut_in)))

    def test_a_dot_and_a_repeated_camera_are_noted(self):
        p, b = self._blocking()
        wide = dataclasses.replace(b, camera=dataclasses.replace(b.camera, hfov=150.0, vfov=170.0))
        self.assertIn('of the frame high', camera_notes(p, wide)[0])
        repeat = "repeats panel 1's camera on the same people: name another side or anchor"
        self.assertEqual(camera_notes({**p, 'panel_index': 2}, b, (p, b)), [repeat])
        self.assertTrue(all(map(RETAKE.search, (repeat, camera_notes(p, wide)[0]))))

    def test_a_near_repeat_is_noted_only_on_the_same_people(self):
        """Dopusk S2P2-S2P3: one wide of three people, then the same one tilted, 0.03 m away."""
        p, b = self._blocking()
        x, y, z = b.camera.position
        near = dataclasses.replace(b, camera=dataclasses.replace(b.camera, position=(x + 0.3, y, z)), roll=12.0)
        after = {**p, 'panel_index': 2}
        self.assertIn('repeats panel 1', ' '.join(camera_notes(after, near, (p, b))))
        self.assertNotIn('repeats', ' '.join(camera_notes(after, near, (p, dataclasses.replace(b, framed=frozenset({'Max'}))))))

    def test_a_shot_of_a_held_thing_needs_no_head(self):
        p, b = self._blocking()
        x, y, z = b.camera.target
        low = dataclasses.replace(b, camera=dataclasses.replace(b.camera, target=(x, y, z - 0.6)))
        p['state']['props'] = [{'name': 'Ring-Of-Power', 'position': "held in Ann's right hand", 'state': 'held'}]
        p['state']['props'].append({'name': 'Ann-Phone', 'position': "held in Ann's left hand", 'state': 'held'})
        for target, noted in (('Ann', True), ('Ring-Of-Power', False), ("Ann's hand holding the Ring-Of-Power", False),
                              ('Ann-Phone', False)):
            shot = {**p, 'drama_requirements': {'focus_priority': {'primary_target': target}}}
            self.assertEqual('head off the frame' in ' '.join(camera_notes(shot, low)), noted, target)
        self.assertIn('head off the frame', ' '.join(camera_notes(p, dataclasses.replace(low, screen=('Ann-Phone', 'Ann')))))

    def test_a_focus_thing_out_of_frame_and_reach_is_noted(self):
        """Sevens.07 S3P2: a CU of the placard, the lens on where its reader starts his walk to it."""
        p, b = self._blocking()
        x, y, z = b.camera.position
        away = dataclasses.replace(b, camera=dataclasses.replace(b.camera, target=(2 * x - b.camera.target[0],
                                                                                   2 * y - b.camera.target[1], z)))
        aimed = lambda c, target, *props: [n for n in camera_notes({**p, 'state': {**p['state'], 'props': list(props)},
            'drama_requirements': {'focus_priority': {'primary_target': 'Ann', 'secondary_target': target}}}, c) if 'focus target' in n]
        self.assertIn('[guest-bed]', aimed(away, 'guest-bed')[0])
        self.assertTrue(RETAKE.search(aimed(away, 'guest-bed')[0]))
        self.assertEqual(aimed(b, 'long-sofa'), [])
        by_it = dataclasses.replace(b.poses['Ann'], x=0.8, y=0.3)
        self.assertEqual(aimed(dataclasses.replace(away, poses={'Ann': by_it}), 'guest-bed'), [])
        cup = {'name': 'Cup', 'position': 'on [guest-bed]', 'state': 'resting'}
        self.assertIn('[guest-bed]', aimed(away, 'Cup', cup)[0])
        for elsewhere in ({'position': "in Ann's right hand", 'state': 'held'}, {'state': 'moving'}):  # a taxi drives in
            self.assertEqual(aimed(away, 'Cup', {**cup, **elsewhere}), [])

    def test_a_standing_person_cut_at_the_neck_is_noted(self):
        """Dopusk S2P1: both men over the one lying lost their heads; must_show makes it Pass 1B's to retry."""
        p = {**panel(actor('Ann', 'standing at the [long-sofa]'), actor('Max', 'standing in front of Ann'), scale='MS',
                     drama_requirements={'focus_priority': {'primary_target': 'Ann'}}), 'panel_index': 1}
        b = panel_blocking(p, None, REFS.get, '9:16')
        x, y, z = b.camera.target
        low = dataclasses.replace(b, camera=dataclasses.replace(b.camera, target=(x, y, z - 2.0)), ots=None)
        self.assertEqual(low.framed, {'Ann', 'Max'})
        for must, retried in ([], False), (['Max'], True):
            p['state']['must_show'] = must
            note = next(n for n in camera_notes(p, low) if n.startswith('Max') and ('head' in n or 'neck' in n))
            self.assertEqual(bool(RETAKE.search(note)), retried, note)

    def test_a_set_up_that_comes_back_a_third_time_is_noted(self):
        """Unforgiven-v3 S2: P2, P4 and P8 were one picture, a close-up and the other place cut between them."""
        p, b = self._blocking()
        x, y, z = b.camera.position
        near, away = (dataclasses.replace(b, camera=dataclasses.replace(b.camera, position=(x + dx, y, z))) for dx in (0.3, 2.0))
        shots = [{**p, 'panel_index': i} for i in range(1, 6)]
        self.assertEqual([i for i, _ in repeated_setups(shots, [b, away, near, away, b])], [5])
        self.assertIn('panels 1, 3', repeated_setups(shots, [b, away, near, away, b])[0][1])
        self.assertEqual(repeated_setups(shots, [b, away, near, None, dataclasses.replace(b, framed=frozenset())]), [])

    def test_one_seat_camera_films_a_third_of_a_ride(self):
        """Hitchhiker E02: the windshield two-shot was 24 of 42 panels."""
        front, over = (SimpleNamespace(shot=s, camera=s) for s in ('windshield-front', 'ots:driver>front-passenger'))
        ride = [{'panel_index': i} for i in range(1, 8)]
        (idx, note), = repeated_mounts(ride, [front, over, front, None, front, over, front])
        self.assertEqual(idx, 5)
        self.assertIn('panels 1, 3', note)
        self.assertTrue(RETAKE.search(note))
        others = [SimpleNamespace(shot=s, camera=s) for s in 'abcdef']
        for n, noted in ((5, 1), (6, 0)):  # three of eight panels, then exactly a third
            shots = [front] * 3 + others[:n]
            self.assertEqual(len(repeated_mounts([{'panel_index': i} for i in range(len(shots))], shots)), noted)

    def test_annotate_reports_them(self):
        p, _ = self._blocking()
        scene = {'scene_id': 1, 'panels': [p, {**p, 'panel_index': 2, 'state': {**p['state']}}]}
        (sid, idx, note), = annotate([scene], REFS.get)['notes']
        self.assertEqual((sid, idx), (1, 2))
        self.assertIn("repeats panel 1's camera", note)


class RaisedHighAngleTests(unittest.TestCase):
    def test_a_high_angle_stands_over_people_up_on_a_wire(self):
        """Sevens.07 S3P4: a 'High-angle' WS under fighters 14 m up."""
        anchors = {**ANCHORS, 'room_height_m': 18.0}
        up = {n: dataclasses.replace(q, floor_m=12.0) for n, q in pair(1.2).items()}
        p = talk('WS', camera_angle='High-angle')
        p['drama_requirements']['composition_style'] = 'Centered'
        camera, *_ = panel_camera(p, 'View-From-Entrance', up, ROOM_M, 18.0, (9, 16), anchors)
        self.assertGreater(camera.position[2], up['Ann'].head_z)
        self.assertLess(camera.position[2], 18.0)


class HeadTests(unittest.TestCase):
    """Unforgiven S5P2: two men against a rock, both views 'saw' both by their chests; the one chosen cut both heads off."""

    def test_a_chest_under_the_frame_is_seen_but_has_no_head(self):
        b = panel_blocking(panel(actor('Ann', 'standing at the [long-sofa]'), scale='MCU'), None, REFS.get, '9:16')
        x, y, z = b.camera.target
        low = dataclasses.replace(b.camera, target=(x, y, z - 0.6))
        self.assertEqual([_heads(c, b.poses, ['Ann'], b.room_m) for c in (b.camera, low)], [1, 0])
        self.assertEqual(_seen(low, b.poses, ['Ann'], b.room_m), 1)
        p = {**panel(actor('Ann', 'standing at the [long-sofa]'), scale='MCU',
                     drama_requirements={'focus_priority': {'primary_target': 'Ann'}}), 'panel_index': 1}
        self.assertIn('Ann, its focus, has the head off the frame', camera_notes(p, dataclasses.replace(b, camera=low)))
