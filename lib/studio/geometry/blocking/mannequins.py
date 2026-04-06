"""A posed person as geometry: gaze, head, face and mannequin parts."""
import math
import re

from lib.studio.geometry.positions.positions import SEAT_M, Pose
from lib.studio.geometry.render3d.bodies import _offset, grip_of
from lib.studio.geometry.render3d.held import Held, middle

_NECK_PITCH = 35  # max mannequin head tilt, degrees; the eyes do the rest
_FEET_Z_M = 0.1  # aim height of a feet insert
_LYING_FEET_Z_M = 0.22
_LYING_FEET_M = 1.5  # from a lying body's head to its feet (`bodies._skeleton`)
# aim height above the floor of a hands insert, by posture: at the waist standing, the lap seated, the mattress lying
_HANDS_Z_M = {'standing': 1.0, 'seated': 0.65, 'kneeling': 0.6, 'crouching': 0.5, 'crawling': 0.1,
               'lying': 0.3}
_FACING_REACH_M = 3.0  # objects farther than this are not what someone faces


def _part_z(part: str, pose: Pose) -> float:
    """Height above the floor a body-part insert aims at."""
    if part == 'FEET':
        return _LYING_FEET_Z_M if pose.posture == 'lying' else _FEET_Z_M
    return _HANDS_Z_M[pose.posture] + pose.rise_m


def _part_at(part: str | None, pose: Pose, room_m) -> tuple[float, float]:
    """Where the framed part of someone is, in metres: a lying body's feet are its length from the head."""
    x, y = pose.metres(room_m)
    if part != 'FEET' or pose.posture != 'lying' or pose.animal:
        return x, y
    a = math.radians(pose.axis_deg)
    return x - _LYING_FEET_M * math.sin(a), y + _LYING_FEET_M * math.cos(a)


_CHEST_M = 0.45  # from the eyes


def _head(pose: Pose, room_m, drop: float = 0.0) -> tuple[float, float, float]:
    x, y = pose.metres(room_m)
    return x, y, pose.head_z - drop


def _chest(pose: Pose, room_m) -> tuple[float, float, float]:
    """Under the head, or along a lying body from it."""
    if pose.posture != 'lying':
        return _head(pose, room_m, _CHEST_M)
    (x, y, z), rad = _head(pose, room_m), math.radians(pose.axis_deg)
    return x - math.sin(rad) * _CHEST_M, y + math.cos(rad) * _CHEST_M, z


def _face_up(pose: Pose) -> bool:
    """Lying on the back, looking at nobody: the face is to the sky, the facing is the head end."""
    return pose.posture == 'lying' and pose.body_deg is not None and not pose.looks_at and not pose.prone


_CROWN_ABOVE_EYE_M = 0.12


def _linked(a: Pose, b: Pose, a_name: str, b_name: str) -> bool:
    """One carries the other, in arms or on its back: one body, never a blocker or an over-the-shoulder for each other."""
    return b_name in (a.carried_by, a.mount) or a_name in (b.carried_by, b.mount)


def gaze_target(name: str, poses: dict, room_m) -> str | None:
    """The person this actor looks at: the one positions.resolve turned them toward (not someone standing in
    between); a landmark gaze is nobody. Unresolved poses: the nearest person on their bearing (within 3°)."""
    pose = poses[name]
    if pose.looks_at is not None:
        return pose.looks_at if pose.looks_at in poses else None
    x, y = pose.metres(room_m)
    rad = math.radians(pose.facing_deg)
    fx, fy = math.sin(rad), -math.cos(rad)  # anchor facing: 0 = toward the entrance (−y), 90 = toward +x
    hits = []
    for other, p in poses.items():
        ox, oy = p.metres(room_m)
        dist = math.hypot(ox - x, oy - y)
        if other != name and dist > 0.1 and (fx * (ox - x) + fy * (oy - y)) / dist > math.cos(math.radians(3)):
            hits.append((dist, other))
    return min(hits)[1] if hits else None


def head_pitch(name: str, poses: dict, room_m) -> float:
    """Degrees, > 0 up: toward the head of the person this actor looks at (gaze_target), else level."""
    if (other := gaze_target(name, poses, room_m)) is None:
        return 0.0
    pose, target = poses[name], poses[other]
    dist = math.dist(pose.metres(room_m), target.metres(room_m))
    return math.degrees(math.atan2(target.head_z - pose.head_z, dist))


def mannequin_id(name: str) -> str:
    return re.sub(r'[^a-z0-9]+', '-', name.lower())


def _mannequin(name: str, pose: Pose, poses: dict[str, Pose], room_m, color=(0.5, 0.5, 0.5)) -> dict:
    """render3d.shapes.build_mannequin occupant for a pose; poses (everyone) give the head pitch toward a gaze target."""
    sx, sy = pose.metres(room_m)
    up = _face_up(pose)  # pitched to the sky, the head turned about so its crown keeps to the pillow
    yaw = _model_yaw(pose.facing_deg + 180 * up)
    return {'id': mannequin_id(name), 'color': color, 'hip': [sx, sy],
            'head': [sx, sy, pose.head_z],
            'yaw_pitch': [yaw, 90.0 if up else -90.0 if pose.face_down else max(-_NECK_PITCH, min(_NECK_PITCH, head_pitch(name, poses, room_m)))
                          if name in poses else 0.0],
            'body_yaw': _model_yaw(pose.axis_deg), 'posture': pose.posture, 'seat_z': 0.45 - SEAT_M * pose.low, 'floor_z': pose.floor_m,
            **({'prone': True} if pose.prone else {}), **({'aloft': pose.aloft} if pose.aloft else {}),
            **({'animal': list(pose.animal)} if pose.animal else {})}


def held_at(h: Held, pose: Pose, room_m) -> tuple[tuple, tuple]:
    """(the hand, the middle of the prop) of something they hold, as the sketch draws it."""
    person = _mannequin('x', pose, {}, room_m)
    hand, direction = grip_of(h, pose.posture, person['seat_z'], pose.head_z - pose.floor_m, pose.prone)
    return tuple(_offset((*person['hip'], pose.floor_m), person['body_yaw'], 0, *at) for at in (hand, middle(h, hand, direction)))


def _model_yaw(deg: float) -> float:
    """Anchor facing → model yaw (0 = +y)."""
    rad = math.radians(deg)
    return math.degrees(math.atan2(-math.sin(rad), -math.cos(rad)))
