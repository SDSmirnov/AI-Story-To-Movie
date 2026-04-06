"""The camera of a plate (refs.plates): its panel's, pulled back until the ground and water the action takes are in frame."""
import itertools
import math

from lib.studio.geometry.blocking.blocking import Camera, _scale_fov, basis, gate_width, projector
from lib.studio.geometry.blocking.boats import Spot, carried_box
from lib.studio.geometry.blocking.lens_clearance import _hides
from lib.studio.geometry.blocking.room_model import RoomBlocking, drawn
from lib.studio.geometry.positions.room_solids import _footprint, match_anchor, solid_parts

PLATE_GATE = (16, 9)  # a portrait panel keeps the place around it
PULL_M = 4.0  # with plates.NEAR_M within SAME_SHOT_M: the mannequin layer still stands on the plate
_BACK_M, _UP_M = (0.0, 1.0, 2.0, 3.0, 4.0), (0.0, 1.0, 2.0)
_TILT_DEG, _WIDER, _HFOV_MAX = tuple(range(0, 41, 4)), (1.0, 1.15, 1.3), 75.0
_FRAME_WEIGHT = 3  # a lost corner of the panel's frame for so many points of the action
_MARGIN, _LENS_PAD_M, _AHEAD_M = 0.03, 0.4, 2.0
_COVER_MAX_M = 8.0  # a longer anchor is ground or a wall, not a thing the action uses


def action_points(b: RoomBlocking) -> list[tuple[float, float, float]]:
    """What the plate must hold, in metres: where people stand and their heads, the boats' berths, the things the motion names."""
    points = [(*m.metres(b.room_m), z) for n in drawn(b) for m in b.poses[n].members for z in (m.floor_m, m.head_z)]
    for boat in b.boats:
        spot, (w, l) = Spot.of_box(boat.box, b.room_m), carried_box(boat.label)
        points += [(*spot.at(i * w / 2, k * l / 2), 0.0) for i in (-1, 1) for k in (-1, 1)]
    for item in filter(None, (match_anchor(i, b.anchors, strict=True) for i in sorted(b.needed))):
        fw, fd = _footprint(item, b.room_m)
        if max(fw, fd) <= _COVER_MAX_M:
            x, y = float(item.get('x', 0.5)) * b.room_m[0], float(item.get('y', 0.5)) * b.room_m[1]
            points += [(x + i * fw / 2, y + k * fd / 2, float(item.get('z') or 0) * b.room_h) for i in (-1, 1) for k in (-1, 1)]
    return points


def panel_frame(cam: Camera) -> list[tuple[float, float, float]]:
    """The corners of the panel's frame at its target: the plate is the background of all of it."""
    ahead, right, up = basis(cam)
    far = math.dist(cam.position, cam.target)
    w, h = (far * math.tan(math.radians(fov) / 2) for fov in (cam.hfov, cam.vfov))
    return [tuple(t + i * w * r + k * h * u for t, r, u in zip(cam.target, right, up)) for i in (-1, 1) for k in (-1, 1)]


def _crowds(at, ahead: tuple[float, float], lo, hi, hfov: float) -> bool:
    """A solid at the lens, or so near before it that it fills a side of the frame."""
    way = [min(max(c, l), h) - c for c, l, h in zip(at, lo, hi)]
    gap = math.hypot(*way)
    return gap < _LENS_PAD_M or gap < _AHEAD_M and way[0] * ahead[0] + way[1] * ahead[1] > gap * math.cos(math.radians(hfov / 2 + 10))


def plate_camera(b: RoomBlocking, struck: frozenset = frozenset()) -> Camera:
    """The camera nearest to the panel's, on its heading, that holds the most action points, in no solid and with none
    between. struck: what the panel's sketch leaves out."""
    (x, y, z), target = b.camera.position, b.camera.target
    dx, dy = target[0] - x, target[1] - y
    run = math.hypot(dx, dy) or 1.0
    ux, uy, pitch = dx / run, dy / run, math.atan2(target[2] - z, run)
    hfov = _scale_fov(b.camera.hfov, gate_width(b.aspect, PLATE_GATE))
    parts = [p for p in solid_parts(b.anchors, b.room_m, glass=False) if p[0] not in struck]
    points = [*action_points(b), *_FRAME_WEIGHT * panel_frame(b.camera)]
    best = None
    for back, up in itertools.product(_BACK_M, _UP_M):
        at = (x - ux * back, y - uy * back, z + up)
        if math.dist(at, b.camera.position) > PULL_M or (back or up) and any(_crowds(at, (ux, uy), lo, hi, hfov) for _, lo, hi in parts):
            continue
        open_to = [p for p in points if not _hides(at, p, parts)]
        for tilt, wider in itertools.product(_TILT_DEG, _WIDER):
            a, lens = pitch - math.radians(tilt), max(hfov, min(hfov * wider, _HFOV_MAX))
            cam = Camera(at, (at[0] + ux * run, at[1] + uy * run, at[2] + math.tan(a) * run), lens,
                         _scale_fov(lens, PLATE_GATE[1] / PLATE_GATE[0]))
            on = projector(cam)
            seen = sum(all(_MARGIN <= c <= 1 - _MARGIN for c in on(p)[:2]) for p in open_to)
            cost = back + up + tilt / 8 + (wider - 1) * 5
            if best is None or (-seen, cost) < best[0]:
                best = (-seen, cost), cam
    return best[1]
