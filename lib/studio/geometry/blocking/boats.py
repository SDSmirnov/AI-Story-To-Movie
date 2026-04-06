"""Small boats, rowed, sailed or under power: vehicles that stand or go in an outdoor place with their people on deck. A
boat keeps its spot on the shore or the water, its heading and its condition from panel to panel until an action changes
them; people are placed by the boat, never the boat by them."""
import dataclasses
import math
import re
from typing import NamedTuple

from lib.core.utils import ANCHOR
from lib.studio.continuity.ledger import area_of, location_anchors, scene_places
from lib.studio.geometry.blocking.car_track import Spot, bearing
from lib.studio.geometry.blocking.panel_props import _anchor_for_text
from lib.studio.geometry.blocking.resting_spots import carried_box
from lib.studio.geometry.blocking.street_cars import _off_body
from lib.studio.geometry.positions.positions import Pose, panel_place
from lib.studio.geometry.positions.room_solids import match_anchor
from lib.studio.geometry.render3d.outdoor import _MAST_AT, _MAST_M
from lib.studio.geometry.rooms.street_rules import is_water
from lib.studio.geometry.vehicles.seats import is_boat

DECK_M = 0.4  # the deck people stand on, over the water or the beach
_KEPT = ('heading', 'condition')
_NONE = r'(?<!\bno )(?<!\bwithout )(?<!\bwithout a )(?<!\bwithout any )'
_KINDS = tuple((kind, re.compile(rf'{_NONE}\b(?:{words})\b', re.I)) for kind, words in (
    ('cabin', r'wheelhouse|pilot-?house|deck-?house|cabin|cuddy|coach-?roof|superstructure'),
    ('broad', r'broad[- ]beam(?:ed)?|wide[- ]bellied|cargo (?:boat|ship|galley|hold)|merchantman|barge'),
    ('sailing', r'sails?|sailing|sailboat'), ('mast', r'masts?'),
    ('motor', r'motors?|outboards?|inboards?|engines?|motor-?boat|speed-?boat|power-?boat|motor launch|windscreen|windshield')))
_WATER_M = 3.0  # a sheet of water is at least so wide
_NEAR_M = 12.0  # a boat is told of by whatever is so near its berth
OPEN_WATER_M = 20.0  # past this the middle of a sheet is no spot of a boat
_ASHORE_M = 1.0  # of the hull over the waterline when it lies at the shore
# where on deck people are by their words, a share of the length ahead of the middle; clear of a mast and a cabin else
_BOW, _STERN, _WHEEL = (re.compile(rf'\b(?:{words})\b', re.I) for words in (
    'bows?|prow|foredeck', 'stern|aft|transom|tiller|rudder|steering oar',
    'wheelhouse|pilot-?house|cabin|console|helm|(?:steering|at the|behind the) wheel'))
_MIDSHIPS = -0.2
_BY = re.compile(rf'\b(?:at|by|near|beside|under|below|alongside|against)\s+{ANCHOR.pattern}', re.I)
_LAND = re.compile(r'\b(?:on|onto|along)\s+(?:the\s+|a\s+)?(?:[\w-]+\s+){0,2}?(?:pebbles?|sand|gravel|beach|shore|bank|rocks?|quay|pier|jetty|dock)\b|\bashore\b', re.I)
_BEACHED = re.compile(r'\b(?:beached|aground|ashore|stranded|(?:hauled|drawn|pulled|dragged) (?:up|out|onto|on)\b[^,;.]*\b(?:beach|shore|sand|pebbles|shingle|rocks))\b', re.I)
_LEAVES = re.compile(r'\b(?:steps?|jumps?|leaps?|climbs?|gets?|wades?|dives?|falls?)\s+(?:\w+\s+)?(?:out|off|onto|ashore|overboard|into the (?:water|sea|surf))\b', re.I)
_SAIL_DOWN = re.compile(r'\b(?:sails?\b[^,;.]*\b(?:furled|lowered|down|struck|stowed)|(?:furled|lowered|struck|stowed|no)\s+sails?)\b', re.I)
_SAIL_SET = re.compile(r'\bsails?\b[^,;.]*\b(?:set|up|hoisted|raised|filled|full|billow\w*|spread)\b|\b(?:set|hoisted|raised|full|filled) sails?\b', re.I)


class Boat(NamedTuple):
    name: str
    label: str  # its sketch label (room_models 'boat')
    box: dict   # {x, y, yaw}, normalized
    condition: str
    kmh: float
    beached: bool = False


def hull(name: str) -> str:
    """One boat under all its views."""
    return re.sub(r'-(?:Exterior|Interior(?:-.+)?)$', '', name)


def _named(boat: str) -> str:
    return re.escape(hull(boat)).replace(r'\-', '[- ]')


def _aboard(actor: dict, boat: str) -> bool:
    """Their position has them on or in it ('on the Boat deck', not 'beside the beached Boat'), or they have not left it."""
    name = _named(boat)
    return actor.get('aboard') == hull(boat) or bool(re.search(rf"\b(?:in|on|onto|into|aboard|inside)\s+(?:the\s+|a\s+|his\s+|her\s+|their\s+)?(?:[\w-]+\s+){{0,2}}?{name}(?![\w'’-])",
                          ANCHOR.sub('', actor.get('position') or ''), re.I))


def _riders_anchor(state: dict, boat: str) -> str:
    return next((at for a in state.get('actors') or [] if _aboard(a, boat) and (at := (a.get('placement') or {}).get('anchor'))), '')


def _left(actor: dict, boat: str) -> bool:
    """Their position has them on land or by the boat, not in it."""
    text = re.sub(r'[\[\]-]', ' ', actor.get('position') or '')
    return bool(_LAND.search(text) or re.search(
        rf"\b(?:beside|near|by|behind|before|alongside|next to|in front of|off|out of)\s+(?:the\s+)?(?:[\w-]+\s+){{0,2}}?{_named(boat)}(?![\w'’-])", text, re.I))


def _keep_crew(panel: dict, boat: str, crew: dict[str, str]) -> dict[str, str]:
    """{who is aboard: their anchor} after the panel: whoever was, at the same anchor and not told off it, still is
    (marked `aboard`: 'foot pinning the Boat' says no deck), until an action takes them off."""
    crew = dict(crew)
    for actor in (panel.get('state') or {}).get('actors') or []:
        who, at = actor.get('name'), (actor.get('placement') or {}).get('anchor') or ''
        if not _aboard(actor, boat):
            if crew.pop(who, None) != at or _left(actor, boat):
                continue
            actor['aboard'] = hull(boat)
        if not _LEAVES.search(actor.get('motion_action') or ''):
            crew[who] = at
        else:
            crew.pop(who, None)
    return crew


def _keep_berth(panel: dict, prop: dict, was: dict, anchors: dict | None) -> None:
    """A boat that lay at an anchor and is now told of on a sheet of water ('on [strait-water]', 'below [cave-mouth]' beside
    it), under no way, still lies there, whoever and whatever is aboard with it."""
    if was['kmh'] or prop.get('speed_kmh') or not (lay := match_anchor(was['anchor'], anchors or {}, strict=True)) or _sheet(lay):
        return
    text, (w, d) = prop.get('position') or '', anchors['room_m'][:2]
    now, sheet, at = _berth(text, anchors), (_anchor_for_text(text, anchors) or {}).get('id'), lay['id']
    if not now or now is lay or sheet not in {o['id'] for o in anchors.get('objects', []) if _sheet(o)} or not adrift(prop, anchors) \
            and math.hypot((now['x'] - lay['x']) * w, (now['y'] - lay['y']) * d) > _NEAR_M:
        return
    prop['position'] = f'at [{at}], {text}'
    for actor in panel['state'].get('actors') or []:
        spot = actor.get('placement') or {}
        if spot.get('anchor') == sheet and (actor.get('name') in was['crew'] or _aboard(actor, prop['name'])):
            spot['anchor'] = at
            actor['position'] = (actor.get('position') or '').replace(f'[{sheet}]', f'[{at}]')
    for other in panel['state'].get('props') or []:
        if other is not prop and _aboard(other, prop['name']):
            other['position'] = other['position'].replace(f'[{sheet}]', f'[{at}]')


def _cut_away(panels: list[dict], k: int, scene: dict, was: dict, place: str) -> bool:
    """Panel k is in another place than the boat and its crew, whom the scene cuts back to: the boat is not in both."""
    aboard = lambda p: {a.get('name') for a in (p.get('state') or {}).get('actors') or []} & was.get('crew', {}).keys()
    return bool(was) and was['place'] != place and not aboard(panels[k]) and any(
        aboard(p) and area_of(panel_place(p, scene) or '') == was['place'] for p in panels[k + 1:])


def keep_boats(scenes: list[dict], lookup) -> None:
    """Every panel of a place where a boat is has it as a prop: one the panel leaves out (it is only told of: 'on the Boat
    deck') at its riders' anchor, else where it was; a heading or condition left blank is the last one stated there. What
    this fills is marked `kept` and filled anew by each run. One boat is one prop, whichever of its views name it, and is
    in one place. A new scene remembers the boats of its own places only."""
    last: dict[str, dict] = {}
    for scene in scenes:
        panels, listed = scene.get('panels', []), {area_of(p) for p in scene_places(scene)}
        for k, panel in enumerate(panels):
            if not isinstance(state := panel.get('state'), dict):
                continue
            place = area_of(panel_place(panel, scene) or '')
            props = [p for p in state.get('props') or [] if p.get('kept') is not True]
            for prop in props:
                for field in prop.pop('kept', None) or ():
                    prop[field] = ''
            if state.get('time_cut'):
                last = {}
            elif not k:
                last = {n: was for n, was in last.items() if was['place'] in {place, *listed}}
            here = {n: was for n, was in last.items() if was['place'] == place}
            away = {n for n, was in last.items() if _cut_away(panels, k, scene, was, place)}
            if away and panel.get('references'):
                panel['references'] = [r for r in panel['references'] if not (hull(r) in away and is_boat(r, lookup))]
            taken = set(away)
            props = [p for p in props if not is_boat(n := p.get('name') or '', lookup)
                     or hull(n) not in taken and not taken.add(hull(n))]
            for actor in state.get('actors') or []:
                actor.pop('aboard', None)
            told = [p['name'] for p in props if p.get('name')] + list(panel.get('references') or [])
            for name in dict.fromkeys(hull(n) for n in (*told, *here) if is_boat(n, lookup) and hull(n) not in away):
                prop, was = next((p for p in props if hull(p.get('name') or '') == name), None), here.get(name, {})
                if prop and was:
                    _keep_berth(panel, prop, was, location_anchors(place, lookup))
                crew = _keep_crew(panel, name, was.get('crew', {}))
                at = _riders_anchor(state, name) or was.get('anchor', '')
                if prop is None:
                    if not at:
                        continue
                    props.append(prop := {'name': name, 'position': f'at [{at}]', 'prop_change': 'unchanged', 'state': '', 'hold': '',
                                          'hand': '', **{f: was.get(f, '') for f in _KEPT}, 'kept': True})
                elif filled := [f for f in _KEPT if not prop.get(f) and was.get(f)]:
                    prop.update({f: was[f] for f in filled}, kept=filled)
                stated = ANCHOR.search(prop.get('position') or '')
                last[name] = {'place': place, 'anchor': _riders_anchor(state, name) or (stated[1] if stated else at), 'crew': crew,
                              'kmh': prop.get('speed_kmh') or 0,
                              **{f: prop.get(f) or '' for f in _KEPT}}
            if props or state.get('props'):
                state['props'] = props


def sail(text: str) -> str:
    return 'furled' if _SAIL_DOWN.search(text) else 'canvas up' if _SAIL_SET.search(text) else ''


def label_of(name: str, condition: str, lookup) -> str:
    """The sketch label: what stands on its hull ('cabin motor boat'), and how its sail is."""
    text = f"{name.replace('-', ' ')}. {(lookup(name) or lookup(f'{name}-Exterior') or {}).get('visual_desc') or ''}"
    kinds = [kind for kind, words in _KINDS if words.search(text)]
    if 'sailing' not in kinds and ('mast' not in kinds or 'motor' in kinds):  # a launch's mast holds its lights and radar
        return f"{' '.join(k for k in kinds if k not in ('mast', 'broad')) or 'open'} boat"
    return ('cabin ' if 'cabin' in kinds else 'broad ' if 'broad' in kinds else '') + 'sailing boat' + (f', {how}' if (how := sail(condition)) else '')


def _station(text: str, label: str) -> float:
    """How far along the hull their words have someone; the wheel of a boat under power is in its wheelhouse or behind its
    console, a sailing one's aft."""
    if _BOW.search(text):
        return 0.28
    if _STERN.search(text):
        return -0.3
    if not _WHEEL.search(text) or label == 'open boat':
        return _MIDSHIPS
    return -0.3 if 'sailing' in label else 0.1 if 'cabin' in label else 0.0


def shore(x: float, y: float, anchors: dict) -> tuple[tuple[float, float], float] | None:
    """(the way into the water, how far in the point is, negative on land) at the waterline nearest to it, in metres;
    None in a place with no water, or with no shore of it. An edge of the water on the place's own is no shore."""
    w, d = anchors['room_m'][:2]
    edges = []
    for o in anchors.get('objects', []):
        if not is_water(o):
            continue
        (cx, hx), (cy, hy) = ((float(o.get(at, 0.5)) * size, float(o.get(wide) or 0) * size / 2)
                              for at, wide, size in (('x', 'width_x', w), ('y', 'depth_y', d)))
        if min(hx, hy) * 2 < _WATER_M:
            continue
        for along, across, half, far, size, other, wide, way in ((x, cx, hx, y, w, cy, hy, lambda s: (s, 0.0)),
                                                                 (y, cy, hy, x, d, cx, hx, lambda s: (0.0, s))):
            for side in (-1, 1):
                edge = across + side * half
                if 0.5 < edge < size - 0.5:
                    edges.append((math.hypot(along - edge, max(0.0, abs(far - other) - wide)), way(-side), (edge - along) * side))
    return min(edges)[1:] if edges else None


def _moored(x: float, y: float, yaw: float | None, size, anchors: dict) -> Spot:
    """The boat at an anchor: afloat on it, or, nearer the shore than its hull, in the water with its end or its flank
    _ASHORE_M up the beach; farther inland than its length, it lies there. Its bow as stated (`yaw`), else to the shore
    from an anchor on land, along the shore on the water."""
    w, d = anchors['room_m'][:2]
    if not (near := shore(x, y, anchors)):
        return Spot(x, y, yaw if yaw is not None else 90.0 if w >= d else 180.0)
    (nx, ny), deep = near
    if yaw is None:
        yaw = bearing(-nx, -ny) if deep <= 0 else bearing(abs(ny), abs(nx))
    (rx, ry), (fx, fy) = Spot(0, 0, yaw).turned(1, 0), Spot(0, 0, yaw).turned(0, 1)
    reach = abs(rx * nx + ry * ny) * size[0] / 2 + abs(fx * nx + fy * ny) * size[1] / 2
    push = 0.0 if -deep > size[1] else max(0.0, reach - _ASHORE_M - deep)
    return Spot(x + nx * push, y + ny * push, yaw)


def _sheet(o: dict) -> bool:
    return bool(o.get('width_x')) and is_water(o)


def _berth(text: str, anchors: dict) -> dict | None:
    """The anchor its position has it at: on a sheet of water, the one it lies by ('afloat on [strait-water] close under
    [cave-mouth]'), for a sheet's point is its middle, 60 m off the shore."""
    at = _anchor_for_text(text, anchors)
    by = (match_anchor(i, anchors, strict=True) for i in _BY.findall(text)) if at and _sheet(at) else ()
    return next((o for o in by if o and not _sheet(o)), at)


def adrift(prop: dict, anchors: dict) -> str | None:
    """The sheet of open water, over OPEN_WATER_M each way, a boat's position names with nothing it lies by."""
    at, (w, d) = _berth(prop.get('position') or '', anchors), anchors['room_m'][:2]
    return at['id'] if at and _sheet(at) and min(at['width_x'] * w, (at.get('depth_y') or 0) * d) > OPEN_WATER_M else None


def boats(panel: dict, anchors: dict, lookup, poses: dict[str, Pose]) -> tuple[Boat, ...]:
    """Each boat of the panel at the anchor its position names, else its people's (_moored), its bow to what its heading
    names."""
    state, (w, d), out = panel.get('state') or {}, anchors['room_m'][:2], []
    for prop in state.get('props') or []:
        name = prop.get('name') or ''
        if not is_boat(name, lookup) or not (
                item := _berth(prop.get('position') or '', anchors)
                or match_anchor(_riders_anchor(state, hull(name)), anchors, strict=True)):
            continue
        x, y = float(item.get('x', 0.5)) * w, float(item.get('y', 0.5)) * d
        heading, condition, kmh = prop.get('heading') or '', prop.get('condition') or '', prop.get('speed_kmh')
        goal = match_anchor(heading.strip('[] '), anchors, strict=True)
        aim = poses[heading].metres((w, d)) if heading in poses else \
            (float(goal.get('x', 0.5)) * w, float(goal.get('y', 0.5)) * d) if goal else (x, y)
        label = label_of(name, condition, lookup)
        spot = _moored(x, y, bearing(aim[0] - x, aim[1] - y) if math.dist(aim, (x, y)) > 0.5 else None, carried_box(label), anchors)
        out.append(Boat(hull(name), label, {'x': spot.x / w, 'y': spot.y / d, 'yaw': spot.yaw}, condition,
                        kmh if isinstance(kmh, (int, float)) else 0, bool(_BEACHED.search(f"{prop.get('position')}; {condition}"))))
    return tuple(out)


def masts(afloat: tuple[Boat, ...], room_m) -> list[tuple]:
    """[(id, low corner, high corner)] of their masts, a little thicker than drawn: what a lens looks past."""
    at = [(b.name, *Spot.of_box(b.box, room_m).at(0, -_MAST_AT * carried_box(b.label)[1])) for b in afloat if 'sailing' in b.label]
    return [(f'{n}-mast', (x - 0.2, y - 0.2, 0.0), (x + 0.2, y + 0.2, _MAST_M)) for n, x, y in at]


def by_boats(panel: dict, afloat: tuple[Boat, ...], poses: dict[str, Pose], room_m) -> dict[str, Pose]:
    """People placed by the boats: whoever is aboard on the deck, where their words have them along it; whoever is not,
    and stands where the hull is, off its side."""
    out = {}
    for boat in afloat:
        name, spot, (width, length) = boat.name, Spot.of_box(boat.box, room_m), carried_box(boat.label)
        aboard = {a['name']: f"{a.get('position')}. {a.get('pose')}" for a in (panel.get('state') or {}).get('actors') or []
                  if a.get('name') in poses and _aboard(a, name)}
        at = {n: spot.local(*poses[n].metres(room_m)) for n in aboard}
        middle = [sum(p[i] for p in at.values()) / len(at) for i in (0, 1)] if at else None
        for n, text in aboard.items():
            right, ahead = (max(-side, min(side, at[n][i] - middle[i])) for i, side in ((0, width * 0.3), (1, length * 0.12)))
            x, y = spot.at(right, _station(text, boat.label) * length + ahead)
            out[n] = dataclasses.replace(poses[n], x=x / room_m[0], y=y / room_m[1], floor_m=DECK_M, rides=poses[n].rides or f'aboard {name}')
        out |= _off_body({n: p for n, p in poses.items() if n not in aboard and not p.rides and not p.carried_by and p.floor_m < DECK_M},
                         0, name, boat.label, spot, room_m)
    now = poses | out
    return {n: dataclasses.replace(p, facing_deg=bearing(*(a - b for a, b in zip(now[p.looks_at].metres(room_m), p.metres(room_m)))))
            if p.looks_at in now and p.looks_at != n else p for n, p in out.items()}


def without_boats(panel: dict, lookup) -> dict:
    """The panel less its boats: for what tracks things left lying (lost_found), which a boat is not."""
    state = panel.get('state') or {}
    return {**panel, 'state': {**state, 'props': [p for p in state.get('props') or [] if not is_boat(p.get('name') or '', lookup)]}}
