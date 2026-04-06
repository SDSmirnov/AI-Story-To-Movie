"""Which way someone crosses the frame: a cut to them still going the same way keeps it, or they seem to turn back."""
import math

from lib.studio.continuity.ledger import _IN_PLACE, _MOVE, area_of, panel_place
from lib.studio.geometry.blocking.blocking import Camera, basis
from lib.studio.geometry.positions.positions import Pose, resolve

_WENT_M = 1.0  # a shorter move has no direction
_ALONG_COS = math.cos(math.radians(60))  # a body turned farther from its way is not going that way
_ACROSS_SIN = math.sin(math.radians(20))  # nearer the lens's axis they come or go: neither side of the frame


def _going(panel: dict, who: str, pose: Pose) -> bool:
    """Still on the way in this panel, not arrived: they ride, or their own motion goes somewhere."""
    motion = next((a.get('motion_action') for a in (panel.get('state') or {}).get('actors') or [] if a.get('name') == who), '')
    return bool(pose.bike or pose.mount or _MOVE.search(_IN_PLACE.sub(' ', motion or '')))


def across(camera: Camera, way: tuple[float, float]) -> int:
    """1: this way (a unit vector on the ground) runs to frame-right, -1: to frame-left, 0: along the lens."""
    right = basis(camera)[1]
    share = way[0] * right[0] + way[1] * right[1]
    return 0 if abs(share) < _ACROSS_SIN else 1 if share > 0 else -1


def carried_way(panel: dict, scene: dict | None, who: str, pose: Pose, anchors: dict) -> tuple[tuple[float, float], int] | None:
    """(way, side of the frame it ran to) of someone the panel just before showed going the way they still go, by the
    camera `annotate` stored on it; None after a time cut, from another place, or when they turned, arrived or lie."""
    panels = (scene or {}).get('panels') or []
    at = next((i for i, p in enumerate(panels) if p.get('panel_index') == panel.get('panel_index')), 0)
    if not at or (panel.get('state') or {}).get('time_cut') or not _going(panel, who, pose):
        return None
    before, (w, d) = panels[at - 1], anchors['room_m']
    if before.get('camera_look_x') is None or area_of(panel_place(before, scene)) != area_of(panel_place(panel, scene)) \
            or not any(a.get('name') == who and a.get('in_frame') for a in (before.get('state') or {}).get('actors') or []) \
            or not (was := resolve(before, anchors).get(who)):
        return None
    (x, y), (x0, y0) = pose.metres((w, d)), was.metres((w, d))
    if (went := math.hypot(x - x0, y - y0)) <= _WENT_M:
        return None
    way = (x - x0) / went, (y - y0) / went
    camera = Camera((before['camera_x'] * w, before['camera_y'] * d, 0.0),
                    (before['camera_look_x'] * w, before['camera_look_y'] * d, 0.0), 0.0, 0.0)
    side = across(camera, way)
    rad = math.radians(pose.axis_deg)
    along = pose.posture != 'lying' and way[0] * math.sin(rad) - way[1] * math.cos(rad) >= _ALONG_COS
    return (way, side) if side and along else None


def reverses(camera: Camera, carried: tuple[tuple[float, float], int] | None) -> bool:
    return bool(carried) and across(camera, carried[0]) == -carried[1]
