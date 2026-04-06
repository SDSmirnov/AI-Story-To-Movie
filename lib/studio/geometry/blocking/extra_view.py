"""A second picture of the place for what fills a panel's frame and its own view's picture lacks or cuts."""
from dataclasses import replace

from lib.core.utils import rooftop
from lib.studio.geometry.blocking.background_lines import _drawn_objects, _projected, frame_share, lens_clear_m
from lib.studio.geometry.blocking.blocking import Camera, _scale_fov, on_frame
from lib.studio.geometry.blocking.panel_checks import _CLOSE_SCALES
from lib.studio.geometry.blocking.room_model import RoomBlocking
from lib.studio.geometry.blocking.view_choice import usable_views
from lib.studio.geometry.render3d import lens_lines
from lib.studio.geometry.rooms.room_models import classify_object, is_mound, walkable_floor_m
from lib.studio.geometry.rooms.room_sketch import build_sketch_spec
from lib.studio.geometry.views.view_catalog import _OUTDOOR_VIEW_SUFFIXES, ZOOM_SUFFIX, ZOOM_VIEWS
from lib.studio.geometry.views.view_geometry import zoom_holds

# Thresholds chosen on the outdoor panels of four test projects, not on rendered results.
_BIG = 0.05  # share of the panel's frame a thing covers to need a picture
_LEGIBLE = 0.01  # share of a view's picture that still shows what a thing looks like
# share of a thing inside a frame: the panel shows it from _SHOWN, a picture lacks it under _CUT and has it from _WHOLE
_CUT, _SHOWN, _WHOLE = 0.3, 0.45, 0.75
_SPAN = 0.5  # of the place: a wall or a cliff this long is in every picture


def _cameras(b: RoomBlocking, suffixes: list[str]) -> dict[str, Camera]:
    spec = build_sketch_spec(b.anchors, [f'{b.location}-{s}' for s in suffixes], {}, outdoor=True)
    return {v['suffix']: Camera(*lens_lines.view_line(v), v['hfov_degrees'], _scale_fov(v['hfov_degrees'], v['height_px'] / v['width_px']))
            for v in spec['views']}


def _held(b: RoomBlocking, camera: Camera, oid: str) -> float:
    """Share of the object inside the camera's frame."""
    points = _projected(replace(b, camera=camera), {oid})[oid]
    return sum(map(on_frame, points)) / len(points)


def _big_in_frame(b: RoomBlocking) -> list[dict]:
    clear = lens_clear_m(b)
    return [o for o in _drawn_objects(b.anchors)
            if classify_object(o) != 'patch' and not is_mound(o) and walkable_floor_m(o) is None
            and max(o['size_m'][0] / b.room_m[0], o['size_m'][1] / b.room_m[1]) < _SPAN
            and frame_share(b.camera, o) >= _BIG and _held(b, b.camera, o['id']) >= _SHOWN
            and not lens_lines.blocks_lens(o, b.camera.position, b.camera.target, reach=clear)]


def _same_side(a: Camera, c: Camera, o: dict) -> bool:
    x, y, _ = o['center_m']
    return (x - a.position[0]) * (x - c.position[0]) + (y - a.position[1]) * (y - c.position[1]) > 0


def extra_view(panel: dict, b: RoomBlocking, lookup) -> dict | None:
    """{'ref', 'shows'}: the outdoor view that shows whole, from the panel's side, most of the big things in frame which the
    panel's own picture (its view's zoom when the render takes that) lacks or cuts. Not for a close shot, whose
    background is soft, nor on a rooftop."""
    if b.suffix not in _OUTDOOR_VIEW_SUFFIXES or rooftop(b.location) or b.screen or b.scale in _CLOSE_SCALES \
            or panel.get('location_variations') or not (big := _big_in_frame(b)):
        return None
    zoom = f'{b.suffix}-{ZOOM_SUFFIX}'
    own = zoom if lookup(f'{b.location}-{zoom}') and zoom_holds(zoom, b.anchors, panel) else b.suffix
    others = [s for s in usable_views(b.location, b.suffix, lookup) if s != b.suffix and s not in ZOOM_VIEWS]
    cameras = _cameras(b, [own, *others])
    lacked = [o for o in big if _held(b, cameras[own], o['id']) < _CUT]
    shown = {s: [o for o in lacked if _held(b, cameras[s], o['id']) >= _WHOLE and _same_side(cameras[s], b.camera, o)
                 and frame_share(cameras[s], o) >= _LEGIBLE] for s in others}
    best = max(others, key=lambda s: (len(shown[s]), sum(frame_share(cameras[s], o) for o in shown[s])), default=None)
    return {'ref': f'{b.location}-{best}', 'shows': sorted(o['id'] for o in shown[best])} if best and shown[best] else None
