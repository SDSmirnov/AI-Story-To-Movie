"""Prompt lines of the place: its light, doors, props and cars."""
import math
import re

from lib.studio.geometry.blocking import blocking
from lib.studio.geometry.blocking.blocking import basis, on_frame, project, sun_line
from lib.studio.geometry.blocking.boats import DECK_M, hull, shore
from lib.studio.geometry.blocking.car_track import Spot
from lib.studio.geometry.blocking.traffic import car_size
from lib.studio.geometry.blocking.lens_clearance import _crossed
from lib.studio.geometry.blocking.panel_props import door_states
from lib.studio.geometry.blocking.resting_spots import FALLEN, _far, carried_box, prop_seen
from lib.studio.geometry.blocking.room_model import RoomBlocking, view_suffix
from lib.studio.geometry.blocking.street_cars import panel_view
from lib.studio.geometry.positions.positions import location_anchors
from lib.studio.geometry.positions.room_solids import within
from lib.studio.continuity.ledger import terrain
from lib.studio.geometry.rooms.street_rules import LANDMARK_GAP_M, is_water, nearest_landmark
from lib.studio.geometry.rooms.room_models import WALL_TOL_M, classify_object, is_facade, open_bed
from lib.studio.geometry.views.view_catalog import _OUTDOOR_VIEW_SUFFIXES
from lib.studio.geometry.views.view_geometry import view_camera
from lib.studio.refs.variations import match_variation_target, panel_variation_requests


def landmark_clause(b: 'RoomBlocking', x_m: float, y_m: float, anchor: str | None = None) -> str:
    """Outdoors, the visible landmark a spot is told by (a zone is open ground): ', 3 m from [barber-pole]'."""
    if b.suffix not in _OUTDOOR_VIEW_SUFFIXES or not (near := nearest_landmark(b.anchors, x_m, y_m, b.room_m)):
        return ''
    mark, gap = near
    return '' if mark == anchor or gap > LANDMARK_GAP_M else f', by [{mark}]' if gap < 1 else f', {gap:.0f} m from [{mark}]'


def _anchor_m(b: 'RoomBlocking', anchor: str) -> tuple[float, float] | None:
    a = next((a for k in ('objects', 'zones') for a in b.anchors.get(k, []) if a.get('id') == anchor), None)
    return (float(a.get('x', 0.5)) * b.room_m[0], float(a.get('y', 0.5)) * b.room_m[1]) if a else None


def prop_lines(b: 'RoomBlocking') -> list[str]:
    lines, acts, spots = [], dict(b.prop_actions), {n: s for n, _, _, s in b.carried if s}
    fallen = {n for n, _, label, _ in b.carried if label.startswith(FALLEN)}
    ridden = {name for name, _ in b.props if hull(name) in {v.name for v in b.boats}} | {n for n, zone, _, s in b.carried if s and not zone}  # car_lines tells it: one car, one line
    for name, anchor in b.props:
        if name in b.low_props or name in ridden:  # low: dropped from the refs too: one instruction, not both
            continue
        if (u := prop_seen(b, anchor, spots.get(name))) is not None:
            doing = f'; meanwhile: {act}' if (act := acts.pop(name, None)) else ''
            at = f'on its side at [{anchor}], as the sketch lays it' if name in fallen \
                else f"upright at [{anchor}], at {spots[name]['by']}'s hand" if (spots.get(name) or {}).get('by') \
                else f"by [{anchor}], clear of everyone there" if name in spots else f"at [{anchor}]"
            spot = (spots[name]['x'] * b.room_m[0], spots[name]['y'] * b.room_m[1]) if name in spots else _anchor_m(b, anchor)
            at += f'{landmark_clause(b, *spot, anchor)}, {math.dist(b.camera.position[:2], spot):.1f} m from the lens' if spot else ''
            lines.append(f"- {name}: {'stands' if at.startswith('upright') else 'lies'} {at}, {'frame-left' if u < 0.5 else 'frame-right'}, in frame: "
                         f"draw it{doing}.")
    traffic = traffic_lines(b, acts)
    return lines + [f"- {name}: is below this {b.scale}'s bottom edge: do not draw it, and do not raise it into the "
                    "frame." for name in b.low_props] + [f'- {name}, in frame, meanwhile: {act}.' for name, act in acts.items()] \
        + car_lines(b) + traffic + boat_lines(b, acts)


_PERSON_M = 1.8
_CLOSE_SCALES = ('ECU', 'CU', 'MCU')
_CAR_SHOWN = 0.2  # share of a car's box in frame that shows it
_CAR_HEIGHTS_M = (0.1, 0.7, 1.2)  # sill, belt line, under the roof


def _car_seen(b: 'RoomBlocking', car: Spot, box: dict, width: float, length: float) -> float | None:
    """The frame u of the riders' car: of its middle on the ground, else of what the frame holds of its box (a near
    lens has the ground under it below the frame). None when the shot does not show it."""
    if (u := prop_seen(b, '', box)) is not None:
        return u
    if _far(b, '', (car.x, car.y, 0.0)):
        return None
    points = [project(b.camera, (*car.at(right * width, ahead * length), z)) for right in (-0.45, 0, 0.45)
              for ahead in (-0.45, -0.22, 0, 0.22, 0.45) for z in _CAR_HEIGHTS_M]
    seen = [p[0] for p in points if on_frame(p)]
    return sum(seen) / len(seen) if len(seen) >= _CAR_SHOWN * len(points) else None


def _one_size(width: float, length: float) -> str:
    """A vehicle's size beside the people: untold, each shot drew another one round the same people."""
    return f'Its one size in every shot: {length:g} m long, {width:g} m wide, {length / _PERSON_M:.1f} times as long as a man is tall'


def _in_car(car: Spot, label: str, width: float, length: float, lens) -> bool:
    """The lens stands in its cabin: over or in an open bed it is outside."""
    right, ahead = car.local(*lens[:2])
    return abs(right) < width / 2 and (open_bed(label) or (0, 0))[1] - length / 2 < ahead < length / 2


def riders_car(b: 'RoomBlocking') -> tuple[str, str, str] | None:
    """(name, 'inside', the window the lens looks out of) when the camera stands in the riders' car (riders: a
    carried entry with no zone), (name, 'seen', line) when the shot shows it, else None."""
    for name, zone, label, spot in b.carried:
        if zone or not spot:
            continue
        car = Spot.of_box(spot, b.room_m)
        width, length = carried_box(label) or (1.8, 4.5)
        right, ahead = car.local(*b.camera.position[:2])
        if _in_car(car, label, width, length, b.camera.position):
            across, along = (t - c for t, c in zip(car.local(*b.camera.target[:2]), (right, ahead)))
            return name, 'inside', ('windshield' if along > 0 else 'rear window') if abs(along) > abs(across) \
                else f"{'right' if across > 0 else 'left'}-side window"
        if (u := _car_seen(b, car, spot, width, length)) is not None:
            middle, nose = (project(b.camera, (*car.at(0, off), 0.0)) for off in (0, 2))
            if min(middle[2], nose[2]) > 0:
                to_right = nose[0] >= middle[0]
            else:  # an end beside or behind the lens has no place in the frame: its way across the view
                to_right = sum(f * r for f, r in zip(car.turned(0, 1), basis(b.camera)[1])) >= 0
            kind = 'open-bed truck' if 'flatbed' in label else 'pickup' if open_bed(label) else 'car'
            return name, 'seen', (f"the {kind} in the roadway{landmark_clause(b, car.x, car.y)}, "
                                  f"{'frame-left' if u < 0.5 else 'frame-right'}, its front toward "
                                  f"{'frame-right' if to_right else 'frame-left'}")
    return None


def car_lines(b: 'RoomBlocking') -> list[str]:
    """Where the riders' car stands in frame and which way its front points, or the window a lens inside it looks
    out of."""
    beds = _bed_lines(b)
    if not (car := riders_car(b)):
        return [] if b.scale in _CLOSE_SCALES else [f'- {name}: the frame shows the part of it round them. {line}' for name, line in beds.items()]
    name, how, where = car
    if how == 'inside':
        return [f'- Camera inside {name.removesuffix("-Exterior")}, looking out through its {where}: its frame and the '
                'car body edge the foreground, out of focus; the street beyond is in focus.']
    return [f"- {name}: {where}; draw it, {'whoever is in its cab' if beds else 'its riders'} seen through its glass.{' ' + beds[name] if name in beds else ''}"]


def _bed_lines(b: 'RoomBlocking') -> dict[str, str]:
    """{the riders' car: line} of one with people in its open bed: its one size, and who is in the bed and who in the cab."""
    out = {}
    for name, zone, label, spot in b.carried:
        if zone or not spot or not (bed := open_bed(label)):
            continue
        car = name.removesuffix('-Exterior')
        back, cab = ([n for n, p in b.poses.items() if n not in b.hidden and p.rides and p.rides.startswith(f"in {car}'s") and ('open bed' in p.rides) is in_it]
                     for in_it in (True, False))
        if back:
            out[name] = (f"{_one_size(*carried_box(label))}; its open bed is the rear {bed[1]:g} m of it, the floor {bed[0]:.1f} m over the road, its sides "
                       f"knee-high: {' and '.join(back)} in the bed, outside the cab, feet on the bed's floor"
                       + (f"; {' and '.join(cab)} inside the cab" if cab else '') + '.')
    return out


_FAST_KMH = 60  # from here on the frame streaks


def _way(b: 'RoomBlocking', car: Spot) -> str:
    """Which way its front points in this frame."""
    (fx, fy, _), right, _ = basis(b.camera)
    dx, dy = car.turned(0, 1)
    across, along = dx * right[0] + dy * right[1], dx * fx + dy * fy
    return ('away from the lens' if along > 0 else 'toward the lens') if abs(along) > abs(across) \
        else f"toward {'frame-right' if across > 0 else 'frame-left'}"


def seen_boats(b: 'RoomBlocking') -> dict[str, tuple[float, str]]:
    """{boat: (frame u, how it stands and what state it is in)} of those the shot shows."""
    out = {}
    for boat in b.boats:
        spot = Spot.of_box(boat.box, b.room_m)
        width, length = carried_box(boat.label)
        part = ''
        if (u := _car_seen(b, spot, boat.box, width, length)) is None:
            ends = [(end, p[0]) for end, off in (('bow', 0.45), ('stern', -0.45)) for x, y in [spot.at(0, off * length)]
                    if on_frame(p := project(b.camera, (x, y, DECK_M))) and not _far(b, '', (x, y, 0.0))]
            if not ends:
                continue
            part, u = ends[0]
        told = [f'cut by the frame, only its {part} in it' if part else '', f'its bow {_way(b, spot)}', boat.condition,
                f'under way at {boat.kmh:g} km/h' if boat.kmh else '']
        out[boat.name] = u, ', '.join(filter(None, told))
    return out


def _aboard(b: 'RoomBlocking', name: str) -> list[str]:
    return [n for n, p in b.poses.items() if p.rides == f'aboard {name}' and n not in b.hidden]


def _to_shore(b: 'RoomBlocking', spot: Spot, beached: bool = False) -> str:
    """How it lies to its shore: told only of the frame, it lay along the beach in one shot and across it in the next; not
    told that it floats, it was drawn up on the pebbles (Monsters S2P11)."""
    if not (near := shore(spot.x, spot.y, b.anchors)):
        return ''
    (out, deep), (ahead, aside) = near, (spot.turned(0, 1), spot.turned(1, 0))
    if deep > 0 and not beached:
        return ('It is afloat: water under its whole hull and along its side'
                + (', and nothing but water between it and the lens, down to the bottom edge of the frame' if _over_water(b, spot) else '')
                + f'; no pebbles, sand or rock under it. {_lie(ahead, aside, out)}')
    return _lie(ahead, aside, out)


def _over_water(b: 'RoomBlocking', spot: Spot) -> bool:
    """Only water from the lens to it: no lens on its deck, no shore or reef on the way."""
    (w, d), cam = b.room_m[:2], b.camera.position[:2]
    def wet(x: float, y: float) -> bool:
        under = [is_water(o) for o in b.anchors.get('objects', []) if within(o, x / w, y / d)]
        return bool(under) and all(under)
    far = math.dist(cam, (spot.x, spot.y))
    return far > _OFF_DECK_M and all(wet(*(c + (s - c) * i / 20 for c, s in zip(cam, (spot.x, spot.y)))) for i in range(18))  # the last tenth is its hull


_OFF_DECK_M = 4.5  # from the middle of a small boat: a lens nearer than this may stand on it


def _lie(ahead: tuple, aside: tuple, out: tuple) -> str:
    if abs(to_sea := sum(p * q for p, q in zip(ahead, out))) < 0.5:
        return (f'It lies along the shore, the beach off its {"port" if sum(p * q for p, q in zip(aside, out)) > 0 else "starboard"} side. ')
    return f'It lies across the shore, its {"stern" if to_sea > 0 else "bow"} to the beach. '


def _on_deck(ahead: float) -> str:
    return 'in its bow' if ahead > 0.15 else 'between its mast and its stern' if ahead < -0.1 else 'amidships'


def _boat_scale(b: 'RoomBlocking', name: str) -> str:
    """How it lies, its size beside the people, and who stands where on it."""
    boat = next(v for v in b.boats if v.name == name)
    (width, length), spot, aboard = carried_box(boat.label), Spot.of_box(boat.box, b.room_m), _aboard(b, name)
    stands = ', '.join(f'{n} {_on_deck(spot.local(*b.poses[n].metres(b.room_m))[1] / length)}' for n in aboard)
    return (f'{_to_shore(b, spot, boat.beached)}{_one_size(width, length)}, '
            'its gunwale at mid-thigh of whoever stands on its deck'
            + (f'; {" and ".join(aboard)} and all it carries are inside that one hull, between its two gunwales, {stands}' if aboard else '') + '.')


def boat_lines(b: 'RoomBlocking', acts: dict[str, str]) -> list[str]:
    lines, spots = [], {v.name: Spot.of_box(v.box, b.room_m) for v in b.boats}
    shown = seen_boats(b)
    for name, (u, told) in shown.items():
        spot, doing = spots[name], f'; meanwhile: {act}' if (act := acts.pop(name, None)) else ''
        lines.append(f"- {name}: one whole boat{landmark_clause(b, spot.x, spot.y)}, "
                     f"{'frame-left' if u < 0.4 else 'frame-right' if u > 0.6 else 'frame-center'}"
                     f"{f', {told}' if told else ''}; its reference shows its build, not its size, heading or "
                     f"state: draw it as here and in the sketch{doing}. {_boat_scale(b, name)}")
    under = [] if b.scale in _CLOSE_SCALES else [v.name for v in b.boats if v.name not in shown and _aboard(b, v.name)]
    return lines + [f"- {name}: {' and '.join(_aboard(b, name))} {'are' if len(_aboard(b, name)) > 1 else 'is'} aboard it, and the "
                    f'frame shows the part round them. {_boat_scale(b, name)}' for name in under]


def traffic_lines(b: 'RoomBlocking', acts: dict[str, str]) -> list[str]:
    """Each other moving car the shot shows: where, which way it drives, how fast; takes its action out of `acts`."""
    lines = []
    for name, label, box, kmh in b.traffic:
        car = Spot.of_box(box, b.room_m)
        if (u := _car_seen(b, car, box, *car_size(label))) is None:
            continue
        speed = '' if not kmh else f" at {kmh:g} km/h" + (', its wheels and the ground streaked' if kmh >= _FAST_KMH else '')
        doing = f'; meanwhile: {act}' if (act := acts.pop(name, None)) else ''
        lines.append(f"- {name}: a moving car{landmark_clause(b, car.x, car.y)}, "
                     f"{'frame-left' if u < 0.4 else 'frame-right' if u > 0.6 else 'frame-center'}, "
                     f"{math.dist((car.x, car.y, 0), b.camera.position):.0f} m from the lens, driving {_way(b, car)}{speed}: draw it{doing}.")
    return lines


_EXTERIOR_DOOR = re.compile(
    r'\b(?:exterior|street|outdoors?|outside|garden|yard|courtyard|balcony|terrace|patio|porch|lawn|deck)\b', re.I
)


def _open_door_void_clause(door_id: str, anchors: dict | None, outdoor: bool) -> str:
    """Guard an open interior-building boundary door against leaking exterior sky or opposite-wall windows."""
    if outdoor or not anchors or not anchors.get('room_m'):
        return ''
    w, d = float(anchors['room_m'][0]), float(anchors['room_m'][1])
    obj = next((o for o in anchors.get('objects') or [] if o.get('id') == door_id), None)
    if not obj:
        return ''
    x, y = float(obj.get('x', 0.5)) * w, float(obj.get('y', 0.5)) * d
    if min(x, w - x, y, d - y) > WALL_TOL_M:
        return ''  # interior partition doorway shows the rest of the same room
    blob = ' '.join(str(obj.get(k) or '') for k in ('id', 'label', 'notes', 'description'))
    if _EXTERIOR_DOOR.search(blob):
        return ''
    return (': solid opaque door leaf matching its closed material (never glass unless stated); through the open '
            'doorway show ONLY a dim enclosed interior hallway/vestibule wall — NEVER exterior sky, city buildings, '
            "or the opposite wall's windows")


def door_lines(states: dict[str, str], anchors: dict | None = None, outdoor: bool = False,
               visible_ids: set[str] | None = None) -> list[str]:
    lines = [
        f"Door [{door}] is {state} in this shot; the location reference shows it "
        f"{'open' if state == 'closed' else 'closed'} — draw it {state}"
        + (': every leaf shut flush in its frame, no light or view through the doorway'
           if state == 'closed' else _open_door_void_clause(door, anchors, outdoor)) + '.'
        for door, state in states.items()
    ]
    if anchors and not outdoor and visible_ids:
        for o in anchors.get('objects') or []:
            oid = o.get('id') or ''
            if (oid in visible_ids and oid not in states and classify_object(o) == 'door'
                    and ((o.get('opens') or '') == 'none' or (o.get('leaf_state') or 'closed') != 'closed')):
                if guard := _open_door_void_clause(oid, anchors, outdoor):
                    lines.append(f"Open doorway [{oid}]{guard}.")
    return lines


def view_sun_line(anchors: dict | None, suffix: str | None, light: str, medium: str = 'air') -> str:
    """sun_line for an outdoor view's own camera."""
    if suffix not in _OUTDOOR_VIEW_SUFFIXES:
        return ''
    _, _, fdx, fdy = view_camera(suffix, anchors)
    return sun_line((fdx, fdy), light, (anchors or {}).get('sun'), medium)


def _light(panel: dict, scene: dict | None, ref: str) -> str:
    """The light text of the panel's view `ref`; the weather and time of its location variation win over the scene's."""
    text = f"{(scene or {}).get('lighting_master') or ''} {panel.get('lights_and_camera') or ''}"
    axes = next((r.spec.axes for r in panel_variation_requests(panel) if match_variation_target(r.target, [ref])), {})
    if axes.get('weather', 'clear') != 'clear':
        return 'overcast'
    if (time := axes.get('time')) and not blocking._OVERCAST.search(text):
        return 'night' if time == 'evening' else time
    return text


def arm_lines(b: RoomBlocking) -> list[str]:
    """The streets the frame looks into over a crossroad, by the buildings no facade of this one hides, nearest first."""
    lines = []
    walls = {'objects': [o for o in b.anchors.get('objects', []) if is_facade(o)]}
    for arm in b.arms:
        if on_frame(p := project(b.camera, (*arm.here, 1.5))):
            side = 'left' if p[0] < 1 / 3 else 'right' if p[0] > 2 / 3 else 'middle'
            seen = [re.sub(rf'^{arm.place.lower()}-(?:left-|right-)?', '', o['id']).replace('-', ' ') for o in arm.facades()
                    if not _crossed(walls, b.camera.position[:2], arm.near_end(o), *b.room_m, standing_only=False)]
            lines.append(f"{arm.place} opens off the crossroad at the {side} of the frame"
                         f"{': in it ' + ', '.join(seen[:2]) if seen else ''}.")
    return lines


def place_block(panel: dict, scene: dict | None, lookup) -> str:
    """Door and sun lines for a panel without room blocking."""
    ref = panel_view(panel, scene, lookup)
    suffix = view_suffix(ref)
    anchors = location_anchors(ref, lookup) if suffix else None
    if not anchors:
        return ''
    return '\n'.join(filter(None, [*door_lines(door_states(panel, anchors), anchors, suffix in _OUTDOOR_VIEW_SUFFIXES),
                                   view_sun_line(anchors, suffix, _light(panel, scene, ref), terrain(ref, lookup)[1])]))
