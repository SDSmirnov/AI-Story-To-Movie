"""How the people of one group stand: abreast, in a line, along both sides, scattered, in a ring."""
import dataclasses
import math
import re

from lib.core.prompts import FORMATIONS
from lib.core.utils import ANCHOR
from lib.studio.geometry.positions.people_names import persons_named
from lib.studio.geometry.positions.positions import Pose
from lib.studio.geometry.positions.room_solids import within

GROUP_MAX, _RING_MAX = 5, 8  # of a bigger group this many are drawn
_ABREAST_M, _LINE_M = 0.6, 1.2  # between two people side by side
_RING_CLEAR_M = 1.2  # a ring's radius past whoever it closes on
_WALL_M, _SIDE_M = 0.6, 1.5  # two sides: off each wall, or off the middle of the way between them
_LOW_M = 0.4  # nobody of a ring stands in a thing taller than this
_RING = re.compile(r'\b(?:in an? (?:\w+ )?(?:ring|circle)|(?:ring|circle) (?:a?round)|(?:encircl|surround)(?:e?s|e|ing)?)\b(.*)', re.I | re.S)
_SIDES = re.compile(r'\b(?:both|two|opposite) (wall|side)s\b|\btwo rows\b', re.I)
_LINE = re.compile(r'\b(?:in|forming) (?:an? )?(?:\w+ )?(?:line|row|chain|rank)\b', re.I)
_SCATTERED = re.compile(r'\b(?:scattered|spread out|loose (?:rush|group|cluster|order))\b', re.I)
_SCATTER = ((1.3, -0.9), (-1.2, 0.8), (-1.7, -1.1), (0.9, 1.5))  # (to the side, ahead), metres


def _toward(x: float, y: float, to: tuple[float, float]) -> float:
    """Anchor facing from a point to another: 0 = toward the entrance."""
    return math.degrees(math.atan2(to[0] - x, y - to[1])) % 360


def _ring(at: tuple, count: int, inner: list[tuple], room_m, anchors: dict) -> list[tuple]:
    mid = tuple(sum(c) / len(inner) for c in zip(*inner)) if inner else at
    radius = max(_SIDE_M, max((math.dist(mid, p) for p in inner), default=0.0) + _RING_CLEAR_M)
    tall = [o for o in anchors.get('objects') or [] if float(o.get('height_m') or 0) > _LOW_M]

    def free(x: float, y: float) -> bool:
        return 0.2 < x < room_m[0] - 0.2 and 0.2 < y < room_m[1] - 0.2 \
            and not any(within(o, x / room_m[0], y / room_m[1]) for o in tall)

    circle = [(mid[0] + radius * math.sin(a), mid[1] + radius * math.cos(a)) for a in (math.tau * i / 24 for i in range(24))]
    spots = [p for p in circle if free(*p)]
    if len(spots) < count:
        return []
    return [(*p, _toward(*p, mid)) for p in (spots[i * len(spots) // count] for i in range(count))]


def _sides(at: tuple, count: int, walls: bool, room_m) -> list[tuple]:
    """Facing each other across the room's length, or on both sides of where they are said to be."""
    long = 1 if room_m[1] >= room_m[0] else 0
    middle = room_m[1 - long] / 2 if walls else at[1 - long]
    off = middle - _WALL_M if walls else _SIDE_M
    rows, out = (count + 1) // 2, []
    for i in range(count):
        along = min(room_m[long] - 0.3, max(0.3, at[long] + (i // 2 - (rows - 1) / 2) * _SIDE_M))
        across = middle + (off if i % 2 else -off)
        x, y = (across, along) if long else (along, across)
        out.append((x, y, _toward(x, y, (middle, along) if long else (along, middle))))
    return out


def _said(text: str) -> str:
    """The formation the words tell."""
    return next((f for f, words in (('ring', _RING), ('both-sides', _SIDES), ('scattered', _SCATTERED), ('line', _LINE))
                 if words.search(text)), 'together')


def _offsets(formation: str, count: int) -> list[tuple[float, float]]:
    """(to the side, ahead) of each of the rest, from the first."""
    if formation == 'scattered':
        return list(_SCATTER[:count - 1])
    step = _LINE_M if formation == 'line' else _ABREAST_M
    return [((i + 1) // 2 * step * (-1) ** i, 0.0) for i in range(1, count)]


def with_company(name: str, pose: Pose, heads: int, text: str, poses: dict[str, Pose], anchors: dict,
                 stated: str = '') -> Pose:
    """The pose of a group of `heads` people with the spots of the others (`Pose.company`), standing as `stated`, else
    as its position text says; a ring or two sides place the first one too."""
    if heads < 2 or pose.animal:
        return pose
    text = ANCHOR.sub('', text)  # [arena-chalk-circle] is a place
    room_m, at = anchors['room_m'], pose.metres(anchors['room_m'])
    count, spots = min(heads, GROUP_MAX), []
    formation = stated if stated in FORMATIONS else _said(text)
    if formation == 'ring':
        around = ring[1] if (ring := _RING.search(text)) else text
        inner = [poses[n].metres(room_m) for n in persons_named(around, [n for n in poses if n != name])]
        spots = _ring(at, min(heads, _RING_MAX), inner, room_m, anchors)
    elif formation == 'both-sides':
        spots = _sides(at, count, bool(re.search(r'\bwalls\b', text, re.I)), room_m)
    if spots:
        (x, y, deg), *rest = spots
        pose = dataclasses.replace(pose, x=x / room_m[0], y=y / room_m[1], facing_deg=deg, body_deg=None)
    else:
        a = math.radians(pose.axis_deg)
        rest = [(x, y, pose.facing_deg) for side, ahead in _offsets(formation, count)
                for x, y in [(at[0] - math.cos(a) * side + math.sin(a) * ahead, at[1] - math.sin(a) * side - math.cos(a) * ahead)]
                if 0 < x < room_m[0] and 0 < y < room_m[1]]
    return dataclasses.replace(pose, company=tuple((x / room_m[0], y / room_m[1], deg) for x, y, deg in rest))
