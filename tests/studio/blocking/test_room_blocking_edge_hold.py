"""A person the frame's side cuts at the neck is panned in, else out (camera_rig._hold_edge)."""
import dataclasses
import math
import unittest

from lib.studio.geometry.blocking.blocking import Camera, project
from lib.studio.geometry.blocking.camera_rig import _hold_edge
from lib.studio.geometry.blocking.in_frame import _edge_of_frame, _seen
from lib.studio.geometry.blocking.mannequins import _head
from lib.studio.geometry.positions.positions import Pose

ROOM = (20.0, 20.0)
LENS = Camera((10.0, 7.0, 1.5), (10.0, 10.0, 1.2), 36.0, 20.7)


def at(x, y=10.0, posture='standing'):
    return Pose(x / ROOM[0], y / ROOM[1], 0.0, posture, None, 'text')


class EdgeHoldTests(unittest.TestCase):
    def held(self, poses, required=()):
        names = frozenset(poses)
        return _hold_edge(LENS, poses, names - {'Ann'}, names, frozenset(required), ROOM)

    def column(self, camera, pose):
        return project(camera, _head(pose, ROOM))[0]

    def test_a_head_past_the_side_is_panned_in_keeping_the_subject_s(self):
        poses = {'Ann': at(10.0), 'Bob': at(11.0)}
        camera = self.held(poses)
        for pose in poses.values():
            self.assertTrue(0.05 <= self.column(camera, pose) <= 0.95)
        self.assertEqual((camera.position, camera.hfov), (LENS.position, LENS.hfov))
        self.assertAlmostEqual(math.dist(camera.position[:2], camera.target[:2]), 3.0)

    def test_one_who_cannot_be_held_is_panned_out(self):
        poses = {'Ann': at(9.2), 'Bob': at(11.1)}
        camera = self.held(poses)
        self.assertNotEqual(camera, LENS)
        self.assertFalse(_seen(camera, poses, ['Bob'], ROOM) or _edge_of_frame(camera, poses['Bob'], ROOM))
        self.assertTrue(0.05 <= self.column(camera, poses['Ann']) <= 0.95)

    def test_a_must_show_person_is_never_panned_out(self):
        self.assertEqual(self.held({'Ann': at(9.2), 'Bob': at(11.1)}, ['Bob']), LENS)

    def test_a_head_over_the_top_is_not_the_side_s(self):
        poses = {'Ann': at(10.0), 'Bob': dataclasses.replace(at(10.3), floor_m=2.0)}
        self.assertLess(project(LENS, _head(poses['Bob'], ROOM))[1], 0)
        self.assertIs(self.held(poses), LENS)

    def test_nobody_cut_moves_nothing(self):
        self.assertIs(self.held({'Ann': at(10.0), 'Bob': at(10.5)}), LENS)
