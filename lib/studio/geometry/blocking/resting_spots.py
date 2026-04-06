"""Where a thing left lying is drawn, and whether the frame sees it."""
import math
import re

from lib.studio.geometry.blocking.blocking import project
from lib.studio.geometry.blocking.car_track import bearing
from lib.studio.geometry.blocking.panel_props import prop_claims
from lib.studio.geometry.blocking.room_model import RoomBlocking
from lib.studio.geometry.positions.people_names import persons_named
from lib.studio.geometry.positions.positions import Pose
from lib.studio.geometry.positions.room_solids import match_anchor
from lib.studio.geometry.rooms.room_models import bike_kind
from lib.studio.geometry.rooms.room_sketch import build_sketch_spec

_DEPTH_BANDS = (1.5, 4.0)  # foreground / mid-ground limits, metres, of a close camera


def _floor_point(b: 'RoomBlocking', anchor: str) -> tuple[float, float, float]:
    w, d = b.room_m
    item = next(o for o in [*b.anchors.get('objects', []), *b.anchors.get('zones', [])] if o.get('id') == anchor)
    return float(item.get('x', 0.5)) * w, float(item.get('y', 0.5)) * d, 0.0


def _far(b: 'RoomBlocking', anchor: str, point: tuple | None = None) -> bool:
    """A close shot cannot show what rests past _DEPTH_BANDS' far edge from its lens (Amontillado S4P7/P8: the bottle
    15 m back in a CU's bokeh, referenced, was drawn at Montresor's face)."""
    return b.scale in ('CU', 'ECU', 'MCU') and math.dist(b.camera.position,
                                                         point or _floor_point(b, anchor)) > _DEPTH_BANDS[1]


_CLEAR_M = {'lying': 1.1}  # a person's clearance from a carried thing's box; a lying body is long
_CLEAR_UPRIGHT_M = 0.5
_SPOT_STEP_M, _SPOT_REACH_M, _SPOT_BEARINGS = 0.5, 15.0, 16


def _bike_kind(name: str, lookup) -> str:
    """bike_kind, a make's name ('BMW-R90S') read from its card."""
    card = lookup(name) or lookup(f'{name}-Exterior') or {}
    desc = card.get('video_visual_desc') or card.get('visual_desc') or ''
    return bike_kind(name) or (bike_kind(desc.split(',')[0]) if card.get('type') == 'Vehicle' else '')


def carried_label(name: str, lookup) -> str:
    """A carried thing's sketch label: the sketch sizes it by kind (a Vehicle ref: a car's box, unless a two-wheeler)."""
    if kind := _bike_kind(name, lookup):
        return kind.replace('_', ' ')
    return name.replace('-', ' ') + (' vehicle' if (lookup(name) or {}).get('type') == 'Vehicle' else '')


def _carried(panel: dict, anchors: dict, lookup) -> tuple:
    """((prop, zone, label, spot | None), ...): the lost-and-found props lying on a zone. One on furniture would sit
    inside its box: the block's line alone places it."""
    zones = {z.get('id') for z in anchors.get('zones', [])}
    claims = prop_claims(panel, anchors)
    marked = {c.name: c.spot for c in claims if c.carried}
    return tuple((c.name, c.resting_anchor, carried_label(c.name, lookup), marked[c.name])
                 for c in claims if c.name in marked and c.resting and c.resting_anchor in zones)


FALLEN = 'fallen '  # opens its sketch label, before its kind (room_models.KEYWORD_DIMS_M)
_FALLEN = re.compile(r'\b(?:on its side|fallen|toppled|overturned|pinning)\b', re.I)
_COVERS = re.compile(r'\bbehind it\b|\bcover\b', re.I)
_BESIDE = re.compile(r'\b(?:beside|next to|alongside)\b', re.I)
_SADDLE_M = 0.8
_PARKED_M = 0.6  # its middle from whoever stands at it, about to get on
_LEGS_M, _COVER_M, _BY_M = 1.3, 0.9, 1.1  # its middle from the head of whom it pins, whom it covers, whom it lies by
_PIN_M = 0.7  # ... and aside of the pinned legs: its end lies on them


def _stands_at(actor: dict, bike: str) -> bool:
    """'standing beside the motorcycle', 'at the BMW R90S'."""
    its = r'[-\s]+'.join(map(re.escape, bike.removesuffix('-Exterior').split('-')))
    return bool(re.search(rf'\b(?:beside|next to|alongside|at|by)\s+(?:(?:the|his|her|their)\s+)?(?:parked\s+)?'
                          rf'(?:{its}|motorcycle|motorbike|moped|scooter|bicycle|bike)\b(?![-\s]+(?:rack|path|lane|trail)\b)',
                          actor.get('position') or '', re.I))


def placed_bikes(panel: dict, anchors: dict, poses: dict[str, Pose], lookup={}.get) -> tuple:
    """_carried's entries for the two-wheelers lying on their side by someone: an end across the legs of whom they pin,
    before whom they cover, else beside them; and for one upright 'beside X' who stands, or whom X stands beside: at
    their hand, pointing at its heading, else their way. Aside is the side farther from everyone."""
    w, d = anchors['room_m']
    lie_at = {c.name: c.resting_anchor for c in prop_claims(panel, anchors) if c.resting and c.resting_anchor}
    out = []
    actors = (panel.get('state') or {}).get('actors') or []
    for prop in (panel.get('state') or {}).get('props') or []:
        if not (kind := _bike_kind(prop.get('name') or '', lookup)):
            continue
        text = f"{prop.get('position') or ''}; {prop.get('prop_change') or ''}"
        parked = not _FALLEN.search(text) and _BESIDE.search(prop.get('position') or '')
        who = next((n for n in persons_named(prop['position'] if parked else text, poses) if not poses[n].animal), None)
        if not who and not _FALLEN.search(text):
            who = parked = next((a['name'] for a in actors if a.get('name') in poses and _stands_at(a, prop['name'])), None)
        if not (who and prop['name'] in lie_at and (poses[who].posture == 'standing' if parked else _FALLEN.search(text))):
            continue
        pose, label = poses[who], ('' if parked else FALLEN) + kind.replace('_', ' ')
        if prop.get('lost_and_found') and pose.posture != 'lying':  # they got up since: it lies where it was left
            if spot := prop.get('spot'):
                out.append((prop['name'], lie_at[prop['name']], label, spot))
            continue
        x, y = pose.metres((w, d))
        a = math.radians(pose.axis_deg)
        fx, fy = math.sin(a), -math.cos(a)
        others = [p.metres((w, d)) for n, p in poses.items() if n != who]
        lying, covers = pose.posture == 'lying', _COVERS.search(text)
        ahead, aside = (-_LEGS_M, _PIN_M) if lying else (_COVER_M, 0.0) if covers \
            else (0.0, _PARKED_M if parked else _BY_M)
        x, y = max(((x + fx * ahead + s * fy * aside, y + fy * ahead - s * fx * aside) for s in (-1, 1)),
                   key=lambda at: min((math.dist(at, o) for o in others), default=0.0))
        yaw = pose.axis_deg + 90 * bool(lying or covers)
        if parked and (goal := match_anchor((prop.get('heading') or '').strip('[] '), anchors, strict=True)):
            yaw = bearing(float(goal.get('x', 0.5)) * w - x, float(goal.get('y', 0.5)) * d - y)
        out.append((prop['name'], lie_at[prop['name']], label, {'x': x / w, 'y': y / d, 'yaw': yaw % 360, **({'by': who} if parked else {})}))
    return tuple(out)


def carried_box(label: str) -> tuple[float, float] | None:
    """(width, depth) in metres the sketch gives a thing of this label; None when it draws none (a bottle)."""
    probe = {'id': 'probe', 'label': label, 'x': 0.5, 'y': 0.5, 'z': 0.0, 'width_x': 0, 'depth_y': 0}
    objects = build_sketch_spec({'room_m': [100, 100], 'objects': [probe], 'zones': []}, [], {})['objects']
    return tuple(objects[0]['size_m'][:2]) if objects else None


def clear_spot(anchors: dict, zone: str, label: str, crowds: list[dict[str, Pose]]) -> dict | None:
    """{x, y, yaw} nearest the zone where the thing's box, unturned or turned 90°, clears everyone the crowds place
    (each of the panels it lies in: one spot, or it would jump between shots) and fits the place. Sniper S4P4: the
    armoured car carried to the barber corner was drawn over the body and the man kneeling at it. None: no box, or no
    room for one."""
    if not (box := carried_box(label)) or not (item := next((z for z in anchors.get('zones', []) if z.get('id') == zone),
                                                             None)):
        return None
    w, d = anchors['room_m']
    zx, zy = float(item.get('x', 0.5)) * w, float(item.get('y', 0.5)) * d
    people = [(p.x * w, p.y * d, _CLEAR_M.get(p.posture, _CLEAR_UPRIGHT_M)) for poses in crowds for p in poses.values()]
    for step in range(int(_SPOT_REACH_M / _SPOT_STEP_M) + 1):
        r = step * _SPOT_STEP_M
        for k in range(_SPOT_BEARINGS if r else 1):
            cx, cy = zx + r * math.cos(2 * math.pi * k / _SPOT_BEARINGS), zy + r * math.sin(2 * math.pi * k / _SPOT_BEARINGS)
            for yaw, (hw, hd) in ((0, (box[0] / 2, box[1] / 2)), (90, (box[1] / 2, box[0] / 2))):
                if (hw <= cx <= w - hw and hd <= cy <= d - hd and all(
                        math.hypot(max(abs(px - cx) - hw, 0), max(abs(py - cy) - hd, 0)) > reach for px, py, reach in people)):
                    return {'x': round(cx / w, 4), 'y': round(cy / d, 4), 'yaw': yaw}
    return None


def prop_seen(b: 'RoomBlocking', anchor: str, spot: dict | None = None) -> float | None:
    """The frame u of a prop lying at this anchor (or its carried spot), or None when the shot cannot show it."""
    up = _SADDLE_M if (spot or {}).get('by') else 0.0  # one parked at a hand shows in a medium shot too
    point = (spot['x'] * b.room_m[0], spot['y'] * b.room_m[1], up) if spot else _floor_point(b, anchor)
    u, v, z = project(b.camera, point)
    return u if z > 0 and 0 <= u <= 1 and 0 <= v <= 1 and not _far(b, anchor, point) else None
