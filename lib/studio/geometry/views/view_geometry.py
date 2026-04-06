"""View geometry: room dimensions, aspect ratios, camera rigs, projection."""
import logging
import math
import re

from lib.studio.geometry.views.view_catalog import (
    ROOFTOP_EDGE_VIEWS, VIEW_ALIKE, WIDE_VIEWS, ZOOM_FACTOR, ZOOM_VIEWS, _OUTDOOR_VIEW_SUFFIXES, _X_AXIS_VIEWS,
    _Y_AXIS_VIEWS, rooftop,
)
from lib.studio.geometry.rooms.room_geometry import CAMERA_HEIGHT_M, WALL_INSET_M, room_eye_m
from lib.studio.geometry.rooms.room_height import FALLBACK_ROOM_HEIGHT_M
from lib.studio.geometry.rooms.raised_stations import has_roof, over_the_drop, roof_box_m, station_floor_m
from lib.studio.geometry.rooms.room_models import classify_object, is_facade
from lib.studio.geometry.rooms.street_rules import ACTION_AHEAD, LANDMARK_GAP_M, action_box_m, with_berths

logger = logging.getLogger(__name__)


def _parse_room_dims(visual_desc: str) -> tuple[float, float] | None:
    """Extract (width_m, depth_m) from visual_desc text.

    Prefers explicitly labelled phrases ('4m wide', '7m deep') because unlabelled
    'NxM' patterns give no hint about which axis is width vs depth.
    Returns None when dimensions cannot be reliably parsed.
    """
    desc = visual_desc.lower()
    mw = re.search(r'(\d+(?:\.\d+)?)\s*m(?:eters?)?\s+(?:wide|width|across)', desc)
    md = re.search(r'(\d+(?:\.\d+)?)\s*m(?:eters?)?\s+(?:deep|depth|long|length)', desc)
    if mw and md:
        return float(mw.group(1)), float(md.group(1))
    # Unlabelled NxM — treat first as width, second as depth only as last resort
    m = re.search(r'(\d+(?:\.\d+)?)\s*[x×]\s*(\d+(?:\.\d+)?)\s*m', desc)
    if m:
        return float(m.group(1)), float(m.group(2))
    return None


# Ratios the image backends accept (Gemini ImageConfig). Room views are not
# framed to the film's 9:16/16:9 target: each view targets the physical
# cross-section of the wall it faces and snaps to the nearest supported value.
_SUPPORTED_IMAGE_ASPECTS: tuple[tuple[str, float], ...] = (
    ('1:1', 1.0),
    ('3:2', 3.0 / 2.0),
    ('4:3', 4.0 / 3.0),
    ('16:9', 16.0 / 9.0),
    ('21:9', 21.0 / 9.0),
    ('2:3', 2.0 / 3.0),
    ('3:4', 3.0 / 4.0),
    ('9:16', 9.0 / 16.0),
)
_ULTRAWIDE_MIN_RATIO = 2.25  # reserve 21:9 for genuinely elongated halls/corridors, not 5.5 x 2.7 m rooms


def _nearest_supported_aspect(target: float, *, allow_ultrawide: bool = True) -> str:
    """Snap a physical aspect ratio to the closest backend-supported one."""
    if not math.isfinite(target) or target <= 0:
        return '1:1'
    pool = (_SUPPORTED_IMAGE_ASPECTS if allow_ultrawide or target >= _ULTRAWIDE_MIN_RATIO
            else tuple(item for item in _SUPPORTED_IMAGE_ASPECTS if item[0] != '21:9'))
    return min(
        pool,
        key=lambda item: abs(math.log(target / item[1])),
    )[0]


def _room_view_aspect_ratio(view_suffix: str, dims: tuple[float, float] | None,
                            room_height: float) -> float | None:
    """Physical horizontal:vertical ratio of the wall this view faces.

    Y-axis views see the room width across the frame; X-axis views see the
    room depth. The ceiling height is the vertical extent. Returns None when
    the view or dimensions are unknown.
    """
    if dims is None or room_height <= 0:
        return None
    width, depth = dims
    if view_suffix in _Y_AXIS_VIEWS:
        horizontal = width
    elif view_suffix in _X_AXIS_VIEWS:
        horizontal = depth
    else:
        return None
    return horizontal / room_height


def _view_aspect_ratio(view_suffix: str, dims: tuple[float, float] | None, config: dict,
                       room_height: float | None = None) -> str:
    """Choose image aspect ratio for a room view from physical room dimensions.

    Y-axis views (entrance/far-wall cameras): horizontal span = room width.
    X-axis views (left/right-wall cameras): horizontal span = room depth.
    Vertical span = ceiling height. The result is snapped to the nearest ratio
    the image backend supports, so room views are never forced to the film's
    9:16 or 16:9 target. Falls back to config ref_aspect_ratio only when the
    room dimensions are unavailable.
    """
    fallback = config.get('reference_characters', {}).get('ref_aspect_ratio', '3:4')
    if view_suffix in _OUTDOOR_VIEW_SUFFIXES:  # no ceiling to shape the frame: a landscape plate like a location scout's
        return OUTDOOR_ASPECT
    target = _room_view_aspect_ratio(
        view_suffix,
        dims,
        room_height if room_height is not None else FALLBACK_ROOM_HEIGHT_M,
    )
    if target is None:
        return fallback
    return _nearest_supported_aspect(target, allow_ultrawide=False)


# Camera position (cx, cy) and forward direction (fdx, fdy) per view, in normalised room coords.
_VIEW_CAMERA: dict[str, tuple[float, float, float, float]] = {
    'View-From-Entrance':      (0.5, 0.02,  0.0, +1.0),
    'View-To-Entrance':        (0.5, 0.98,  0.0, -1.0),
    'View-From-Left-Wall':     (0.02, 0.5, +1.0,  0.0),
    'View-From-Right-Wall':    (0.98, 0.5, -1.0,  0.0),
    'View-Center-To-Far':      (0.5, 0.5,   0.0, +1.0),
    'View-Center-To-Entrance': (0.5, 0.5,   0.0, -1.0),
    'View-Center-To-Left':     (0.5, 0.5,  -1.0,  0.0),
    'View-Center-To-Right':    (0.5, 0.5,  +1.0,  0.0),
    'View-By-Far-Wall':        (0.5, 0.85,  0.0, +1.0),
    'View-By-Entrance':        (0.5, 0.15,  0.0, -1.0),
    'View-Primary':            (0.5, 0.25,  0.0, +1.0),   # outdoor: at the anchors' station
    'View-Opposite':           (0.5, 0.75,  0.0, -1.0),   # a quarter in, looking back across the middle
    'View-Ortho-Primary':      (0.0, 0.5,  +1.0,  0.0),   # on the left edge at mid-depth, looking across at the right:
    'View-Ortho-Opposite':     (1.0, 0.5,  -1.0,  0.0),   # in the facade, cut away as a room's wall view cuts its wall
}

# Rooftop cameras, metres: inside an edge ROOF_IN_M in (at most half the roof) and ROOF_IN_Z_M over the deck, pitched
# ROOF_OUT_PITCH_DEG down past the edge, so its parapet crosses the lower frame and the street shows below; outside
# it ROOF_OUT_M out over the drop and ROOF_OUT_Z_M up, aimed at the deck's middle; View-Primary stands back from the
# rear edge as high as it stands back, ROOF_ABOVE_SIZE × the roof's longer side and at least ROOF_ABOVE_MIN_M, so the
# whole roof and its surroundings fit a 28 mm frame.
ROOF_IN_M, ROOF_IN_Z_M, ROOF_OUT_PITCH_DEG = 2.5, 3.0, 25.0
ROOF_OUT_M, ROOF_OUT_Z_M = 4.0, 5.0
ROOF_ABOVE_SIZE, ROOF_ABOVE_MIN_M = 1.5, 10.0
_NOMINAL_ROOF = (20.0, 20.0), (5.0, 5.0, 15.0, 15.0)  # place, roof: without anchors


def _roof(anchors: dict | None) -> tuple[tuple[float, float], tuple[float, float, float, float]]:
    room_m, box = (anchors or {}).get('room_m'), roof_box_m(anchors)
    return ((float(room_m[0]), float(room_m[1])), box) if room_m and box else _NOMINAL_ROOF


def _edge_camera(view_suffix: str, anchors: dict | None) -> tuple[float, float, float, float]:
    (w, d), (x0, y0, x1, y1) = _roof(anchors)
    _, way, (fx, fy) = ROOFTOP_EDGE_VIEWS[view_suffix]
    ox, oy = (fx, fy) if way == 'Out' else (-fx, -fy)  # the edge's outward normal
    half = abs(ox) * (x1 - x0) / 2 + abs(oy) * (y1 - y0) / 2
    reach = half - min(ROOF_IN_M, half) if way == 'Out' else half + ROOF_OUT_M
    return ((x0 + x1) / 2 + ox * reach) / w, ((y0 + y1) / 2 + oy * reach) / d, float(fx), float(fy)


_VIEW_CAMERA.update({s: _edge_camera(s, None) for s in ROOFTOP_EDGE_VIEWS})


def rooftop_rig(view_suffix: str, name: str, anchors: dict | None) -> tuple[tuple, tuple] | None:
    """(lens, look-at point) in metres, z from the roof deck, of a rooftop view's camera; None for any other view."""
    (w, d), (x0, y0, x1, y1) = _roof(anchors)
    mid = ((x0 + x1) / 2, (y0 + y1) / 2, 0.0)
    if view_suffix in ROOFTOP_EDGE_VIEWS:
        cx, cy, fx, fy = _edge_camera(view_suffix, anchors)
        lens = (cx * w, cy * d)
        if ROOFTOP_EDGE_VIEWS[view_suffix][1] == 'In':
            return (*lens, ROOF_OUT_Z_M), mid
        return (*lens, ROOF_IN_Z_M), (lens[0] + fx, lens[1] + fy, ROOF_IN_Z_M - math.tan(math.radians(ROOF_OUT_PITCH_DEG)))
    if view_suffix == 'View-Primary' and rooftop(name):
        up = max(ROOF_ABOVE_MIN_M, ROOF_ABOVE_SIZE * max(x1 - x0, y1 - y0))
        return (mid[0], y0 - up, up), mid
    return None


# Center and By-* stations cut the room at their spot, fourth-wall fashion: what lies behind the cut is removed and the
# view's lens stands back behind it, as a wall view's does behind its WALL_INSET_M cut, so the frame holds the room's
# cross-section (a lens at the station 2 m from a 5.5 m wall framed 4 m of it and cut its floor line off). A By-* cut
# lies BY_CUT_M from the wall it faces, BY_DEPTH_SHARE of the depth in a shallow room: the wall whole, corner to
# corner (0.88 m out at the spot, a 62° lens framed a 1 m slab of the door). Panel cameras stand at the spot.
CUT_STATIONS = frozenset({'View-Center-To-Far', 'View-Center-To-Entrance', 'View-Center-To-Left', 'View-Center-To-Right',
                          'View-By-Far-Wall', 'View-By-Entrance'})
BY_CUT_M, BY_DEPTH_SHARE = 1.5, 0.3
# An object centred before a station's cut whose far face reaches this far past it is partial: the sketch slices it at
# the cut and the anchor block lists it apart, never hidden (Martin-Daphne Center-To-Far: the sofa along the left wall,
# centred 0.1 m short of the cut, vanished whole). A wall view's cut hides what stands against its wall, as before.
CUT_STRADDLE_M = 0.1


def by_run_m(depth_m: float) -> float:
    """Distance of a By-* station from the wall it faces."""
    return min(BY_CUT_M, BY_DEPTH_SHARE * depth_m)


def view_inset_m(view_suffix: str, cx: float, cy: float) -> float | None:
    """How far ahead of a view's spot (cx, cy) its section cut lies: WALL_INSET_M off a wall, 0 at a Center or By-*
    station; None for a view with no cut."""
    return 0.0 if view_suffix in CUT_STATIONS else WALL_INSET_M if _is_wall_camera(cx, cy) else None


LEDGE_OUT_M = 6.0  # out over the drop: the rocks along the edge stand before the lens, whoever hides behind them past them


def ledge_station(fdx: float, fdy: float, anchors: dict) -> tuple[float, float] | None:
    """Where a view of a raised floor with its drop on one side stands (a ledge, a balcony; a roof has its own edge views):
    looking back at it, out over the drop as from a crane; along it, a quarter in, at its middle depth. Turned in place,
    the reverse view had the firing rock behind it (Unforgiven's Boulders: riflemen with nothing to hide behind)."""
    if not (drop := over_the_drop(anchors)) or has_roof(anchors):
        return None
    floors, (w, d) = station_floor_m(anchors), anchors['room_m'][:2]
    x0, y0, x1, y1 = (pick(f[i] for f in floors) for i, pick in enumerate((min, min, max, max)))
    half = abs(fdx) * (x1 - x0) / 2 + abs(fdy) * (y1 - y0) / 2
    back = half + LEDGE_OUT_M if fdx * drop[0] + fdy * drop[1] < -0.7 else half / 2
    return ((x0 + x1) / 2 - fdx * back) / w, ((y0 + y1) / 2 - fdy * back) / d


def view_camera(view_suffix: str, anchor_points: dict | None = None) -> tuple[float, float, float, float]:
    """(x, y, forward_x, forward_y) of a view's camera, normalized. Outdoors View-Primary stands at the anchors'
    station, where its truth image was shot; the other three stand a quarter into the place, looking across its
    middle, so each sees the place's middle and not only what lines the station (Amontillado: 5 of 12 street panels
    stood out of their side view). A raised station's views turn on its deck; a ledge's have stations of their own
    (ledge_station).
    A view stands at its `custom_stations` entry when it has one (custom_station): set by hand, or for a derived
    view by positions.active_stations."""
    if view_suffix in ZOOM_VIEWS:
        if custom := custom_station(view_suffix, anchor_points or {}):
            return custom
        return view_camera(ZOOM_VIEWS[view_suffix], anchor_points)
    if view_suffix in ROOFTOP_EDGE_VIEWS:
        return _edge_camera(view_suffix, anchor_points)
    cx, cy, fdx, fdy = _VIEW_CAMERA[view_suffix]
    room_m = (anchor_points or {}).get('room_m')
    if view_suffix in ('View-By-Entrance', 'View-By-Far-Wall') and isinstance(room_m, (list, tuple)) and len(room_m) >= 2:
        depth_m = float(room_m[1])
        if depth_m > 0:
            offset = by_run_m(depth_m) / depth_m
            return cx, offset if view_suffix == 'View-By-Entrance' else 1.0 - offset, fdx, fdy
    if view_suffix not in _OUTDOOR_VIEW_SUFFIXES:
        return cx, cy, fdx, fdy
    anchors = anchor_points or {}
    if custom := custom_station(view_suffix, anchors):
        return custom
    station = anchors.get('station')
    if not (isinstance(station, (list, tuple)) and len(station) == 2
            and all(isinstance(v, (int, float)) and 0 <= v <= 1 for v in station)):
        station = None
    if view_suffix not in ('View-Primary', *WIDE_VIEWS) and station and (spot := ledge_station(fdx, fdy, anchors)):
        return (*spot, fdx, fdy)
    if view_suffix == 'View-Primary' or (station and anchors.get('station_level_m')):
        return (*map(float, station or (cx, cy)), fdx, fdy)
    if view_suffix in WIDE_VIEWS:
        return wide_camera(view_suffix, anchors)
    return (*_out_of_solids(cx, cy, fdx, fdy, anchors), fdx, fdy)


STATION_SPAN = (-0.5, 1.5)  # a custom station may stand outside the place, as a facade is cut, but not far off
_WARNED_STATIONS: set = set()


def custom_station(view_suffix: str, anchors: dict) -> tuple[float, float, float, float] | None:
    """anchors' custom_stations[view_suffix] as (x, y, fdx, fdy), its direction normalised; None when it has none,
    or, warned once, a malformed one (x or y out of STATION_SPAN, no direction)."""
    stations = anchors.get('custom_stations')
    if (raw := stations.get(view_suffix) if isinstance(stations, dict) else None) is None:
        return None
    if (isinstance(raw, (list, tuple)) and len(raw) == 4
            and all(isinstance(v, (int, float)) and math.isfinite(v) for v in raw)
            and all(STATION_SPAN[0] <= v <= STATION_SPAN[1] for v in raw[:2]) and (n := math.hypot(*raw[2:])) > 1e-6):
        return float(raw[0]), float(raw[1]), raw[2] / n, raw[3] / n
    if (key := (view_suffix, repr(raw))) not in _WARNED_STATIONS:
        _WARNED_STATIONS.add(key)
        logger.warning(f"  ⚠️  custom_stations[{view_suffix}] = {raw!r} is not [x, y, fdx, fdy] within "
                       f"{STATION_SPAN}: the default station is used")
    return None


ACTIVE_MARGIN_M = 1.5  # around the anchors a place's panels stand people at
STATION_NEAR_M = 3.0  # no closer to the active area's middle
STATION_MOVE_M = 1.0  # a station nearer than this to the default one is not worth a new camera


def _framing(view_suffix: str, room_m, area: tuple[float, float, float, float], fdx: float, fdy: float) -> tuple[float, float, float]:
    """The middle of an area (metres, ACTIVE_MARGIN_M added) and how far back from it, on a heading along one of the
    place's axes, its width fits the view's lens."""
    x0, y0, x1, y1 = area[0] - ACTIVE_MARGIN_M, area[1] - ACTIVE_MARGIN_M, area[2] + ACTIVE_MARGIN_M, area[3] + ACTIVE_MARGIN_M
    across = abs(fdy) * (x1 - x0) + abs(fdx) * (y1 - y0)
    depth = abs(fdx) * (x1 - x0) + abs(fdy) * (y1 - y0)
    fit = depth / 2 + across / 2 / math.tan(math.radians(_view_rig(view_suffix, room_m)[0]) / 2) + 0.5
    return (x0 + x1) / 2, (y0 + y1) / 2, max(fit, STATION_NEAR_M)


def action_station(anchors: dict) -> list[float] | None:
    """The View-Primary station of a place planned on the ground: before its action box, the whole of it in the lens, as
    a rooftop's camera holds its roof; held in the place, out of solids. A quarter in, the cowboys' rocks and their fire
    lay behind the only truth image (Unforgiven's Box-Canyon). None on a raised floor or with no box."""
    if anchors.get('station_level_m') or not (box := action_box_m(anchors)):
        return None
    w, d = map(float, anchors['room_m'][:2])
    mx, my, back = _framing('View-Primary', (w, d), with_berths(box, anchors), 0.0, 1.0)
    return [round(v, 3) for v in _out_of_solids(mx / w, max(0.0, (my - back) / d), 0.0, 1.0, anchors)]


def unframed_issues(anchors: dict) -> list[str]:
    """Zones the View-Primary lens does not hold from the station: nothing would fix their look."""
    if anchors.get('station_level_m') or not anchors.get('room_m'):
        return []
    w, d = map(float, anchors['room_m'][:2])
    sx, sy, *_ = view_camera('View-Primary', anchors)
    half = math.tan(math.radians(_OUTDOOR_HFOV['View-Primary']) / 2)
    out = [z['id'] for z in anchors.get('zones', []) if abs(float(z.get('x', 0.5)) - sx) * w > (float(z.get('y', 0.5)) - sy) * d * half]
    return [f"View-Primary, {sy * d:.0f} m from the near end, does not show {', '.join(out)}. {ACTION_AHEAD}"] if out else []


def unframed_signs(anchors: dict | None, vocabulary: list[dict] | None) -> list[str]:
    """The place's canon signs (`sign` in its vocabulary) the View-Primary lens does not hold, or the plan left out; a long
    one (a cliff, a beach) is held by any stretch of it."""
    signs = [p['id'] for p in vocabulary or [] if p.get('sign')]
    if not signs or not anchors or anchors.get('station_level_m') or not anchors.get('room_m'):
        return []
    w, d = map(float, anchors['room_m'][:2])
    sx, sy, *_ = view_camera('View-Primary', anchors)
    half = math.tan(math.radians(_OUTDOOR_HFOV['View-Primary']) / 2)
    placed = {o.get('id'): o for o in anchors.get('objects', [])}

    def held(o: dict) -> bool:
        wide, deep = float(o.get('width_x') or 0) * w, float(o.get('depth_y') or 0) * d
        aside = abs(float(o.get('x', 0.5)) - sx) * w - (wide / 2 if wide > LANDMARK_GAP_M else 0)
        ahead = (float(o.get('y', 0.5)) - sy) * d + (deep / 2 if deep > LANDMARK_GAP_M else 0)
        return ahead > 0 and aside <= ahead * half

    return [i for i in signs if i not in placed or not held(placed[i])]


def active_station(view_suffix: str, anchors: dict, area: tuple[float, float, float, float]
                   ) -> tuple[float, float, float, float] | None:
    """A derived outdoor view's station framing the active area (x0, y0, x1, y1 in metres; ACTIVE_MARGIN_M is added):
    on the default camera's heading, its middle on the axis, as near as its width fits the view's lens (0.5 m more),
    no nearer than STATION_NEAR_M and no farther than the default camera, held in the place, out of solids. None
    when the default camera already frames it so (within STATION_MOVE_M) or the area is behind it."""
    w, d = map(float, anchors['room_m'][:2])
    cx, cy, fdx, fdy = view_camera(view_suffix, {k: v for k, v in anchors.items() if k != 'custom_stations'})
    mx, my, fit = _framing(view_suffix, (w, d), area, fdx, fdy)
    default = (mx - cx * w) * fdx + (my - cy * d) * fdy
    if default <= 0:
        return None
    back = min(fit, default)
    sx, sy = min(1.0, max(0.0, (mx - fdx * back) / w)), min(1.0, max(0.0, (my - fdy * back) / d))
    sx, sy = _out_of_solids(sx, sy, fdx, fdy, anchors)
    if math.hypot((sx - cx) * w, (sy - cy) * d) < STATION_MOVE_M:
        return None
    return round(sx, 3), round(sy, 3), fdx, fdy


_LANDMARK_M = 1.5  # what tells one picture of a place from its mirror is at least this tall
_LANDMARK_FROM_M = 3.0
_STATION_STEPS = 20  # per side of the place


def landmark_station(view_suffix: str, anchors: dict) -> list[float] | None:
    """The station nearest the view's present one, on its heading, from which a derived outdoor view has two of the place's
    landmarks in its lens, or one, no rock face before it (walled): Opposite in the middle of a strait sees water, no
    sketch, and the model mirrors the bank it draws there. None on a raised floor, or when no spot in the place frames any."""
    if anchors.get('station_level_m') or not anchors.get('room_m'):
        return None
    w, d = map(float, anchors['room_m'][:2])
    cx, cy, fdx, fdy = view_camera(view_suffix, anchors)
    half = math.tan(math.radians(_view_rig(view_suffix, (w, d))[0]) / 2)
    marks = [(float(o.get('x', 0.5)) * w, float(o.get('y', 0.5)) * d) for o in anchors.get('objects', [])
             if (o.get('height_m') or 0) >= _LANDMARK_M]

    def framed(x: float, y: float) -> int:
        seen = ((ahead, abs((mx - x) * fdy - (my - y) * fdx)) for mx, my in marks
                if (ahead := (mx - x) * fdx + (my - y) * fdy) >= _LANDMARK_FROM_M)
        return sum(side < ahead * half for ahead, side in seen)

    spots = []
    for i in range(_STATION_STEPS + 1):
        for j in range(_STATION_STEPS + 1):
            x, y = i / _STATION_STEPS, j / _STATION_STEPS
            if ((n := framed(x * w, y * d)) and _out_of_solids(x, y, fdx, fdy, anchors) == (x, y)
                    and not walled(view_suffix, anchors, (x, y))):
                spots.append((walled(view_suffix, anchors, (x, y), 2 * WALLED_M), -min(n, 2), math.hypot((x - cx) * w, (y - cy) * d), x, y))
    return [*min(spots)[3:], fdx, fdy] if spots else None


# Drawn open or low: a camera may stand among them. Anything else taller than the eye is a solid.
_SEE_THROUGH = frozenset({'tree', 'parasol', 'pool', 'door', 'gate', 'fence', 'patch', 'sidewalk', 'curb', 'plant',
                          'hedge', 'lamppost', 'platform', 'skip'})
CLEAR_M = 0.5  # in front of the solid's face
WALLED_M, _WALLED_SHARE, _LENS_RAYS = 5.0, 2 / 3, 9


def _solid_boxes(anchors: dict, mx: float = 0.0, my: float = 0.0) -> list[tuple[float, float, float, float, bool]]:
    """(x0, x1, y0, y1, is a pool) of each pool and solid over the lens, widened by the margins; a facade is cut away."""
    boxes = []
    for o in anchors.get('objects') or []:
        try:
            x, y, ow, od, h = (float(o.get(k) or 0) for k in ('x', 'y', 'width_x', 'depth_y', 'height_m'))
        except (TypeError, ValueError):
            continue
        kind = classify_object(o)
        if kind == 'pool' or h >= CAMERA_HEIGHT_M and not is_facade(o) and kind not in _SEE_THROUGH:
            boxes.append((x - ow / 2 - mx, x + ow / 2 + mx, y - od / 2 - my, y + od / 2 + my, kind == 'pool'))
    return boxes


def walled(view_suffix: str, anchors: dict, at: tuple[float, float] | None = None, reach_m: float = WALLED_M) -> bool:
    """A solid within reach_m ahead fills most of the view's lens, from its own station or `at`: behind a cliff that
    lines the shore a view shows the cliff's back and nothing of the place."""
    w, d = map(float, anchors['room_m'][:2])
    cx, cy, fdx, fdy = view_camera(view_suffix, anchors)
    x, y = at or (cx, cy)
    boxes = [b for b in _solid_boxes(anchors) if not b[4]]
    half = math.tan(math.radians(_view_rig(view_suffix, (w, d))[0]) / 2)

    def struck(side: float) -> bool:
        rx, ry = fdx - side * fdy, fdy + side * fdx  # a metre ahead, `side` metres across
        for x0, x1, y0, y1, _ in boxes:
            near, far = 0.0, reach_m
            for at_m, r, lo, hi in ((x * w, rx, x0 * w, x1 * w), (y * d, ry, y0 * d, y1 * d)):
                if abs(r) < 1e-9:
                    near, far = (near, far) if lo <= at_m <= hi else (1.0, 0.0)
                    continue
                a, b = sorted(((lo - at_m) / r, (hi - at_m) / r))
                near, far = max(near, a), min(far, b)
            if near <= far:
                return True
        return False

    return sum(struck(half * (2 * i / (_LENS_RAYS - 1) - 1)) for i in range(_LENS_RAYS)) >= _WALLED_SHARE * _LENS_RAYS


def _out_of_solids(cx: float, cy: float, fdx: float, fdy: float, anchors: dict) -> tuple[float, float]:
    """An outdoor camera inside a solid, or closer than CLEAR_M to its face, steps forward until clear of every one
    (Dahl's pool garden: its left camera stood in a pergola); out of a pool it steps back, to see across it (the
    garden's Opposite stood in the water). A facade holds the camera and is cut away instead (room_sketch._edge_cut)."""
    room = anchors.get('room_m')
    if not (isinstance(room, (list, tuple)) and len(room) >= 2
            and all(isinstance(v, (int, float)) and v > 0 for v in room[:2])):
        return cx, cy
    w, d = map(float, room[:2])
    boxes = _solid_boxes(anchors, CLEAR_M / w, CLEAR_M / d)
    for _ in range(len(boxes)):  # a step out of one may land against the next
        hit = next((b for b in boxes if b[0] <= cx <= b[1] and b[2] <= cy <= b[3]), None)
        if not hit:
            break
        x0, x1, y0, y1, seen_across = hit
        behind = (x0 if fdx > 0 else x1) if fdx else (y0 if fdy > 0 else y1)
        way = -1 if seen_across and 0 <= behind <= 1 else 1  # a pool is seen across: step back behind it
        sx, sy = way * fdx, way * fdy
        run = min(([((x1 if sx > 0 else x0) - cx) * w / sx] if sx else [])
                  + ([((y1 if sy > 0 else y0) - cy) * d / sy] if sy else []))  # metres to the first face it meets
        cx, cy = (min(1.0, max(0.0, c)) for c in (cx + run * sx / w, cy + run * sy / d))
    return cx, cy


# Wide views (view_catalog.WIDE_VIEWS): on the curb of the side across from the one filmed, against its frontage,
# WIDE_ALONG of the way in from the end behind the camera, turned WIDE_YAW_DEG off square to that side toward the far
# end (a hero three-quarter angle), on a 24 mm lens: Ortho-Primary's 40 mm square to the facade framed one shopfront
# of a 36 m street (Shekley S2). Off the place's edge, never in it: a wall camera's cut would strike the frontage
# it looks along. Headings are unit vectors in metres, as the sketch reads every view's.
WIDE_YAW_DEG, WIDE_ALONG, WIDE_HFOV = 35.0, 0.15, 74
WIDE_KERB = 0.03  # off an edge with no facade, and the least: past the band a wall camera stands in (_is_wall_camera)


def wide_camera(view_suffix: str, anchors: dict) -> tuple[float, float, float, float]:
    """(x, y, forward_x, forward_y) of a wide view's camera, normalised: CLEAR_M off the street face of the facades
    on its own side, else WIDE_KERB in from that edge, then out of any other solid."""
    yaw = math.radians(WIDE_YAW_DEG)
    sign = 1 if WIDE_VIEWS[view_suffix] == 'View-Ortho-Primary' else -1  # looking toward x=1 from the x=0 side
    fdx, fdy = sign * math.cos(yaw), sign * math.sin(yaw)
    y = WIDE_ALONG if sign > 0 else 1 - WIDE_ALONG
    room = anchors.get('room_m')
    clear = CLEAR_M / float(room[0]) if isinstance(room, (list, tuple)) and room and room[0] else 0.0
    faces = []
    for o in anchors.get('objects') or []:
        try:
            ox, oy, ow, od = (float(o.get(k) or 0) for k in ('x', 'y', 'width_x', 'depth_y'))
        except (TypeError, ValueError):
            continue
        if is_facade(o) and abs(oy - y) <= od / 2 and (ox < 0.5) == (sign > 0):
            faces.append(ox + sign * ow / 2)  # its street face
    if sign > 0:
        x = max(faces) + clear if faces else WIDE_KERB
    else:
        x = min(faces) - clear if faces else 1 - WIDE_KERB
    x = min(1 - WIDE_KERB, max(WIDE_KERB, x))
    return (*_out_of_solids(x, y, fdx, fdy, anchors), fdx, fdy)


_VIEW_CAMERA.update({s: wide_camera(s, {}) for s in WIDE_VIEWS})
_VIEW_CAMERA.update({z: _VIEW_CAMERA[p] for z, p in ZOOM_VIEWS.items()})


def _is_wall_camera(cx: float, cy: float) -> bool:
    """True when a canonical view camera stands on a wall plane.

    Only these cameras get the 0.5 m inset. Center and By-* cameras are
    already defined by their distance from a wall; shifting them would move
    the shot instead of clearing wall-mounted furniture.
    """
    return 0.0 <= min(cx, cy, 1.0 - cx, 1.0 - cy) <= 0.025  # a rooftop's outside camera hangs beyond the place


def _project_image_x(obj_x: float, obj_y: float, view_suffix: str) -> float:
    """Return normalised image-x [0=image-left, 1=image-right] for an object at (obj_x, obj_y)."""
    view_suffix = VIEW_ALIKE.get(view_suffix, view_suffix)
    if view_suffix in ('View-To-Entrance', 'View-Center-To-Entrance', 'View-By-Entrance', 'View-Opposite'):
        return 1.0 - obj_x
    if view_suffix in ('View-From-Left-Wall', 'View-Center-To-Right', 'View-Ortho-Primary'):
        # entrance-side (low Y) → image-right; far-side (high Y) → image-left
        return 1.0 - obj_y
    if view_suffix in ('View-From-Right-Wall', 'View-Center-To-Left', 'View-Ortho-Opposite'):
        # entrance-side (low Y) → image-left; far-side (high Y) → image-right
        return obj_y
    return obj_x  # View-From-Entrance, View-Center-To-Far, View-By-Far-Wall — no mirror


_VIEW_POSITION_LABEL: dict[str, str] = {
    'View-From-Entrance':      'standing at entrance doorway (y=0)',
    'View-To-Entrance':        'standing at far wall (y=1), facing entrance',
    'View-From-Left-Wall':     'at image-left wall (x=0), looking across room',
    'View-From-Right-Wall':    'at image-right wall (x=1), looking across room',
    'View-Center-To-Far':      'at room center, facing far wall',
    'View-Center-To-Entrance': 'at room center, facing entrance',
    'View-Center-To-Left':     'at room center, facing the image-left wall (x=0)',
    'View-Center-To-Right':    'at room center, facing the image-right wall (x=1)',
    'View-By-Far-Wall':        'room cut ~1.5 m before the far wall, facing it: the far wall whole',
    'View-By-Entrance':        'room cut ~1.5 m before the entrance, facing it: the entrance wall whole',
    'View-Primary':            'at the station, facing the primary direction (toward y=1)',
    'View-Opposite':           'three quarters of the way along (y≈0.75), facing back (toward y=0)',
    'View-Ortho-Primary':      'on the left side at mid-depth, looking across toward x=1',
    'View-Ortho-Opposite':     'on the right side at mid-depth, looking across toward x=0',
    'View-Primary-Ortho-Wide': 'on the left curb near the near end, looking across and down the place at the right side',
    'View-Primary-Opposite-Ortho-Wide': 'on the right curb near the far end, looking across and back at the left side',
    **{s: ("just inside the roof's {e} edge, 3 m up, looking out over it" if way == 'Out' else "hovering outside the roof's {e} edge, 5 m up, looking onto the roof").format(e=e.lower())
       for s, (e, way, _) in ROOFTOP_EDGE_VIEWS.items()},
}
_VIEW_POSITION_LABEL.update({z: f'2× zoom of {_VIEW_POSITION_LABEL[p]}' for z, p in ZOOM_VIEWS.items()})


_VIEW_FACING_WALL: dict[str, str] = {
    'View-From-Entrance':      'far wall  (looking toward y=1)',
    'View-To-Entrance':        'entrance wall  (looking toward y=0)',
    'View-From-Left-Wall':     'image-right wall  (looking toward x=1)',
    'View-From-Right-Wall':    'image-left wall  (looking toward x=0)',
    'View-Center-To-Far':      'far wall  (looking toward y=1)',
    'View-Center-To-Entrance': 'entrance wall  (looking toward y=0)',
    'View-Center-To-Left':     'image-left wall  (looking toward x=0)',
    'View-Center-To-Right':    'image-right wall  (looking toward x=1)',
    'View-By-Far-Wall':        'far wall  (looking toward y=1)',
    'View-By-Entrance':        'entrance wall  (looking toward y=0)',
    'View-Primary':            'far end  (looking toward y=1)',
    'View-Opposite':           'near end  (looking toward y=0)',
    'View-Ortho-Primary':      'right side  (looking toward x=1)',
    'View-Ortho-Opposite':     'left side  (looking toward x=0)',
    'View-Primary-Ortho-Wide': 'right side at a three-quarter angle  (looking toward x=1 and the far end)',
    'View-Primary-Opposite-Ortho-Wide': 'left side at a three-quarter angle  (looking toward x=0 and the near end)',
    **{s: ("beyond the roof's {e} edge  (looking out)" if way == 'Out' else 'the roof deck  (looking in across the {e} edge)').format(e=e.lower())
       for s, (e, way, _) in ROOFTOP_EDGE_VIEWS.items()},
}
_VIEW_FACING_WALL.update({z: _VIEW_FACING_WALL[p] for z, p in ZOOM_VIEWS.items()})


def zoom_hfov(parent_hfov_deg: float, factor: float = ZOOM_FACTOR) -> float:
    """Horizontal FOV (degrees) of a centre-crop optical zoom by ``factor`` of ``parent_hfov_deg``."""
    return round(math.degrees(2 * math.atan(math.tan(math.radians(parent_hfov_deg) / 2) / factor)), 1)


def zoom_holds(zoom: str, anchor_points: dict, panel: dict) -> bool:
    """A zoom view's frame holds everything the panel's camera sees at the place's edge and beyond it: its parent, a
    wide plate, would set the near ground round people a long lens films far away."""
    if None in (hfov := panel.get('camera_hfov'), panel.get('camera_x'), panel.get('camera_look_x')):
        return False
    w, d = anchor_points['room_m'][:2]
    x, y = panel['camera_x'] * w, panel['camera_y'] * d
    aim = math.atan2(panel['camera_look_y'] * d - y, panel['camera_look_x'] * w - x)
    vx, vy, fx, fy = view_camera(zoom, anchor_points)

    def off_axis(dx: float, dy: float) -> float:
        return abs(math.degrees(math.atan2(fx * dy - fy * dx, fx * dx + fy * dy)))

    for side in (-1, 1):
        dx, dy = (f(aim + side * math.radians(hfov) / 2) for f in (math.cos, math.sin))
        edge = min(((size if step > 0 else 0) - at) / step for at, step, size in ((x, dx, w), (y, dy, d)) if abs(step) > 1e-9)
        if max(off_axis(dx, dy), off_axis(x + dx * edge - vx * w, y + dy * edge - vy * d)) > _OUTDOOR_HFOV[zoom] / 2:
            return False
    return True


# Horizontal FOV in degrees without room dimensions.
# Outdoor lenses on the 16:9 plate: along the street a 28 mm (65°) shows both sidewalks receding;
# across it a 40 mm (48°) holds the facade square without wide-angle stretch.
OUTDOOR_ASPECT = '16:9'
SAME_SHOT_M = 5.0  # an outdoor picture from farther off than this is copied whole, its framing with it (Dopusk S3P1, P2)
_OUTDOOR_HFOV = {'View-Primary': 65, 'View-Opposite': 65, 'View-Ortho-Primary': 48, 'View-Ortho-Opposite': 48,
                 **dict.fromkeys(ROOFTOP_EDGE_VIEWS, 65), **dict.fromkeys(WIDE_VIEWS, WIDE_HFOV)}
_OUTDOOR_HFOV.update({z: zoom_hfov(_OUTDOOR_HFOV[p]) for z, p in ZOOM_VIEWS.items()})

_VIEW_HFOV: dict[str, int] = {
    'View-From-Entrance':      90,
    'View-To-Entrance':        90,
    'View-From-Left-Wall':     90,
    'View-From-Right-Wall':    90,
    'View-Center-To-Far':      75,
    'View-Center-To-Entrance': 75,
    'View-Center-To-Left':     75,
    'View-Center-To-Right':    75,
    'View-By-Far-Wall':        62,
    'View-By-Entrance':        62,
}


# Wall-facing room views size the lens to frame the opposite wall, like the
# physical aspect ratio does: 90° (18 mm full-frame) down a narrow room forced
# the perspective and blew up near furniture; under 60° (31 mm) the room's
# sides drop out. The margin keeps
# the wall's corners and floor line in frame: the camera stands at 1.55 m, above
# the wall's mid-height, so an exact fit cuts the floor off.
_FIT_HFOV_RANGE = (60.0, 90.0)


_FIT_MARGIN = 1.15


# Wall views and stations (view_inset_m): the cut fixes what is hidden; the
# camera stands behind it, outside the room as on a set with the fourth wall
# removed, so far back that at the cut the frame just fills the room's cross-
# section: floor, side walls and ceiling enter at the cut and the whole room
# beyond it is in frame. A level lens at the cut's edge saw the floor only
# 2.7 m (VFE, 90°) to 4.5 m (side views, 55°) out, cropping the furniture.
ROOM_LENS_HFOV = 75.0  # ≈24 mm full-frame, an interior photographer's lens


MAX_SETBACK_M = 3.0   # behind the wall; past it the lens widens instead


def _view_rig(view_suffix: str, room_m=None, room_h: float | None = None) -> tuple[float, float]:
    """(hfov_degrees, back_m) for a room view; back_m = camera distance behind the cut plane (view_inset_m).

    Views without a cut keep their lens and stand at their canonical position (back_m = 0).
    """
    camera = _VIEW_CAMERA.get(view_suffix)
    if view_suffix in _OUTDOOR_VIEW_SUFFIXES:  # fixed lens; an edge camera stands in the facade plane, the cut ahead
        return _view_hfov(view_suffix, room_m), WALL_INSET_M if _is_wall_camera(*camera[:2]) else 0.0
    if (view_suffix not in _VIEW_HFOV or not camera or view_inset_m(view_suffix, *camera[:2]) is None
            or not isinstance(room_m, (list, tuple)) or len(room_m) < 2):
        return _view_hfov(view_suffix, room_m), 0.0
    room_h = room_h or FALLBACK_ROOM_HEIGHT_M
    width, depth = float(room_m[0]), float(room_m[1])
    span = width if camera[3] else depth
    aw, ah = (int(part) for part in _view_aspect_ratio(view_suffix, (width, depth), {}, room_h).split(':'))
    eye = room_eye_m(room_h)
    # Half the frame's width at the cut: the wall's half span, or floor and ceiling around the eye (in horizontal
    # units through the aspect), whichever is less, so the frame never reaches past the room into the void.
    fill = min(span / 2, min(eye, room_h - eye) * aw / ah)
    if fill <= 0:
        return _view_hfov(view_suffix, room_m, WALL_INSET_M), 0.0
    back = min(fill / math.tan(math.radians(ROOM_LENS_HFOV) / 2), MAX_SETBACK_M + view_inset_m(view_suffix, *camera[:2]))
    hfov = min(_FIT_HFOV_RANGE[1], math.degrees(2 * math.atan(fill / back)))
    return round(hfov, 1), round(back, 2)


def _view_hfov(view_suffix: str, room_m=None, inset_m: float = 0.0) -> float:
    """Horizontal FOV for a room view; the _VIEW_HFOV value without room dimensions."""
    if view_suffix in _OUTDOOR_HFOV:
        return _OUTDOOR_HFOV[view_suffix]
    fixed = _VIEW_HFOV.get(view_suffix, 90)
    camera = _VIEW_CAMERA.get(view_suffix)
    if (view_suffix not in _VIEW_HFOV or view_suffix.startswith('View-By-') or not camera
            or not isinstance(room_m, (list, tuple)) or len(room_m) < 2):
        return fixed
    width, depth = float(room_m[0]), float(room_m[1])
    cx, cy, fdx, fdy = camera
    span, distance = ((width, depth * (1 - cy if fdy > 0 else cy)) if fdy
                      else (depth, width * (1 - cx if fdx > 0 else cx)))
    if _is_wall_camera(cx, cy):
        distance -= inset_m
    if span <= 0 or distance <= 0:
        return fixed
    low, high = _FIT_HFOV_RANGE
    return round(min(high, max(low, math.degrees(2 * math.atan(span * _FIT_MARGIN / 2 / distance)))), 1)

