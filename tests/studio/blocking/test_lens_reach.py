"""Where the lens stands for hands at work, a thing on a lying body, a lying partner's legs, a low look past someone."""
import math
import unittest

from lib.studio.geometry.blocking.camera_rig import _over_look
from lib.studio.geometry.blocking.room_blocking import panel_blocking
from tests.support import ROOM_VIEWS, placement_actor as actor, placement_panel as panel

ROOM = {'room_m': [10, 12], 'room_height_m': 3, 'objects': [
    {'id': 'fuse-panel', 'label': 'Fuse panel', 'x': 0.5, 'y': 0.99, 'z': 0.4, 'width_x': 0.1, 'depth_y': 0.02, 'height_m': 1.8,
     'facing_degrees_y': 0}],
    'zones': [{'id': 'panel-front', 'x': 0.5, 'y': 0.9}, {'id': 'mid-floor', 'x': 0.5, 'y': 0.5}]}
REFS = {f'Hall-{v}': {'type': 'Room', **({'anchor_points': ROOM} if v == 'View-From-Entrance' else {})} for v in ROOM_VIEWS}


def shot(p, primary, **drama):
    p['drama_requirements'] = {'shot_scale': p['scale'], 'camera_angle': 'Eye-level',
                               'focus_priority': {'primary_target': primary}, **drama}
    return panel_blocking(p, None, REFS.get, '16:9')


class LensReachTests(unittest.TestCase):
    def test_hands_at_work_from_behind_are_filmed_over_their_own_shoulder(self):
        p = panel(actor('Bob', 'panel-front', gaze='fuse-panel', pose='both arms reaching to [fuse-panel]'), scale='ECU')
        p |= {'camera_side': 'rear', 'camera_position': 'Bob from behind at fuse-panel'}
        b = shot(p, 'Bob', movement_intent={'target_trajectory': "Hold on Bob's hands at the fuse panel"})
        (x, y), cam = b.poses['Bob'].metres(b.room_m), b.camera
        self.assertGreater(cam.target[1], y + 0.3)  # before him, not his back
        self.assertGreater(cam.position[2], b.poses['Bob'].head_z)
        self.assertLess(math.dist(cam.position[:2], (x, y)), 0.35)

    def test_a_prop_in_a_lying_mans_hip_pocket_is_over_the_ground_at_his_hip(self):
        for pocket in ('right rear pocket', 'rear right pocket'):
            p = panel(actor('Joe', 'mid-floor', posture='lying', position='lying on his side at [mid-floor]'), scale='CU')
            p['state']['props'] = [{'name': 'Magnum', 'position': f"worn in Joe's {pocket}", 'state': 'worn'}]
            b = shot(p, 'Magnum')
            joe, target = b.poses['Joe'], b.camera.target
            self.assertGreater(target[2], 0.2)
            self.assertGreater(b.camera.position[2], 0.2)
            self.assertAlmostEqual(math.dist(target[:2], joe.metres(b.room_m)), 0.7, msg=pocket)

    def test_a_group_shot_stands_clear_of_a_lying_mans_feet(self):
        joe = actor('Joe', 'mid-floor', posture='lying', position='lying on his side at [mid-floor]', gaze='Ann')
        b = shot(panel(joe, actor('Ann', target='Joe', relation='in-front-of', distance=2, posture='crouching', gaze='Joe')), 'Joe')
        pose = b.poses['Joe']
        x, y = pose.metres(b.room_m)
        a = math.radians(pose.axis_deg)
        body = [(x - t * math.sin(a), y + t * math.cos(a)) for t in (0, 0.5, 1.0, 1.5)]
        self.assertGreater(min(math.dist(b.camera.position[:2], at) for at in body), 0.6)

    def test_a_low_lens_behind_someone_backs_off_until_the_head_is_in(self):
        head, target, vfov = (5.0, 5.0, 1.6), (5.0, 11.0, 1.4), 37.0
        for z in (0.9, 0.5, 2.3):
            x, y, height = _over_look(head, (0.0, 1.0), z, target, vfov, [])
            off = abs(height - head[2]) / math.hypot(x, y)
            self.assertLessEqual(math.degrees(math.atan(off)), vfov / 2, z)
