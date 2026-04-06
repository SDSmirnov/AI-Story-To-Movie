"""Inserts of a screen or a held thing: what it is, where it is, the camera on it."""
import dataclasses
import math
import re

from lib.studio.geometry.blocking.blocking import (
    UNCHANGED, Camera, frame_fovs, insert_prop, scale_frame_m, scale_of, screen_device,
)
from lib.studio.geometry.blocking.lens_clearance import _unblock
from lib.studio.geometry.blocking.mannequins import _FACING_REACH_M, _head, held_at
from lib.studio.geometry.blocking.panel_props import _claim_named, _prop_claim_for_target, handling, stated_hold
from lib.studio.geometry.blocking.room_model import _subject
from lib.studio.geometry.positions.positions import Pose
from lib.studio.geometry.positions.prop_holders import holder_of, screen_viewer, worn_by
from lib.studio.geometry.positions.room_solids import _footprint, match_anchor
from lib.studio.geometry.render3d.held import how, in_hand
from lib.studio.geometry.rooms.room_height import resolve_room_height_m
from lib.studio.geometry.rooms.room_sketch import build_sketch_spec

_TIGHT_SHORT_FOV = {'MS': 37.0, 'MCU': 30.0, 'CU': 27.0, 'ECU': 19.5}
_SCREEN_BACK_M, _SCREEN_SIDE_M = 0.35, 0.22  # screen insert camera: behind the head, over the right shoulder
_BY_HEAD_M = (0.05, 0.28)  # hands at work: no back or head before the lens
_HELD_SCREEN_M = (0.35, 0.4)  # held screen: ahead of the eyes, below them
_AT_FACE_M = (0.2, 0.05)  # a prop held there: a rifle at the cheek, a phone at the ear
_STAND_M = 0.6  # an anchor no wider holds one thing, at its top: a microphone's stand
_WORN_M = (0.12, 0.45)  # a prop carried on the body: ahead of the head's centre, below the eyes (a breast pocket)
_AT_HIP = re.compile(r'\b(?:(?:rear|back|trouser|jeans)\s+(?:\w+\s+)?pocket|hip|belt|waist\w*)\b', re.I)
_MOVED_M, _ROOM = 0.15, 1.3  # a prop brought this far is followed, with this much frame round its way
_STANDS = re.compile(r'\b(?:stands?|rises?)\b', re.I)
_HIP_M = 0.7  # ... below the eyes for one at the hip


def _screen(panel: dict, poses: dict[str, Pose]) -> tuple[str, str] | None:
    """(device, viewer) of an insert: a screen device, or a prop the close shot's primary target names. The viewer is
    the framed person who carries, holds or looks at it, else the subject."""
    if not (device := screen_device(panel) or insert_prop(panel)):
        return None
    framed = [a['name'] for a in panel.get('state', {}).get('actors', []) if a.get('in_frame') and a.get('name') in poses]
    state = panel.get('state') or {}
    claim = _prop_claim_for_target(panel, device)
    worn = claim.wearer if claim else worn_by(state, device)
    holder = claim.holder if claim else None
    viewer = next((w for w in [worn, holder] if w in framed), None) or screen_viewer(state, device, framed) \
        or _subject(panel, poses)
    return (device, viewer) if viewer else None


def _insert_kind(panel: dict, device: str, viewer: str) -> str:
    """'worn' a prop (a radio with a screen too) carried on the viewer's body — a pocket, pouch, vest —, '' a
    screen, 'held' an object up in the viewer's hands (filmed from in front: from behind, a CU on the bouquet in the
    Bride's hand showed her back), 'prop' an object resting on a surface (over the shoulder onto it: CRAB S2P2, the
    checklist on the desk under Chen's hand)."""
    claim = _claim_named(panel, device)
    if claim and (claim.wearer == viewer or claim.on_body):
        return 'worn'
    if screen_device(panel):
        return ''
    if claim is None:
        return 'prop'
    resting = claim.state == 'resting' if claim.state else claim.motion_cue == 'resting'
    return 'held' if claim.holder == viewer and not resting else 'prop'


_FRONT_INSERTS = ('worn', 'held')  # filmed from in front of the person carrying the object


def _prop_anchor(state: dict, prop: str, anchors: dict) -> dict | None:
    """The first [anchor] the prop's state position rests on or at."""
    claim = _claim_named(state, prop, anchors)
    return (claim.anchor_item or claim.resting_anchor_item) if claim else None


def _screen_point(panel: dict, device: str, viewer: str, poses: dict[str, Pose], anchors: dict) -> tuple:
    """A prop on the viewer's body: on their chest. Else an anchor the device names within reach of the viewer, else
    held in front of their eyes — at the height of the [anchor] its state rests on when that has one."""
    room_m, pose = tuple(anchors['room_m']), poses[viewer]
    hx, hy, hz = _head(pose, room_m)
    rad = math.radians(pose.facing_deg)
    state = panel.get('state') or {}
    if (kind := _insert_kind(panel, device, viewer)) == 'held' and (
            at := _grip_point(device, handling(panel, device, viewer), pose, room_m, stated_hold(panel, device))):
        return at
    if kind in _FRONT_INSERTS:
        position = next((p.get('position') or '' for p in state.get('props') or [] if p.get('name') == device), '')
        at_face = (stated_hold(panel, device) or how(position)) == 'face'
        ahead, below = _WORN_M if kind == 'worn' else _AT_FACE_M if at_face else (0.3, _HELD_SCREEN_M[1])
        if kind == 'worn' and _AT_HIP.search(position):
            below = _HIP_M
        if pose.posture == 'lying':  # what is below the eyes of someone upright is down the body, which runs back from the head
            along = math.radians(pose.axis_deg)
            return hx - math.sin(along) * below, hy + math.cos(along) * below, hz
        return hx + math.sin(rad) * ahead, hy - math.cos(rad) * ahead, hz - below
    claim = _prop_claim_for_target(panel, device)
    holder = claim.holder if claim and claim.holder == viewer else holder_of(state, device, [viewer])
    rest = _prop_anchor(state, device, anchors)
    if not holder and rest and not screen_device(panel) and max(_footprint(rest, room_m)) <= _STAND_M:
        for o in build_sketch_spec(anchors, [], {})['objects']:  # none for a zone
            x, y, z = o['center_m']
            if o['id'] == rest['id'] and math.dist((x, y), (hx, hy)) <= _FACING_REACH_M:
                return x, y, z + o['size_m'][2] / 2 - 0.1
    if not holder and (item := match_anchor(device, anchors, strict=True)):
        x, y = float(item.get('x', 0.5)) * room_m[0], float(item.get('y', 0.5)) * room_m[1]
        if math.dist((x, y), (hx, hy)) <= _FACING_REACH_M:
            z = float(item.get('z') or 0.0) * resolve_room_height_m(anchors)[0]
            return x, y, z if z > 0 else hz - _HELD_SCREEN_M[1]
    ahead, below = _HELD_SCREEN_M
    top = float((rest or {}).get('height_m') or 0.0)
    if rest and screen_device(panel) and not holder:
        # a monitor standing on a desk in front of them: at the desk's depth, its centre above the desktop (CRAB S2P7)
        x, y = float(rest.get('x', 0.5)) * room_m[0], float(rest.get('y', 0.5)) * room_m[1]
        along = (x - hx) * math.sin(rad) - (y - hy) * math.cos(rad)
        if 0 < along <= _FACING_REACH_M:
            ahead = min(max(along, 0.45), 1.2)
            return (hx + math.sin(rad) * ahead, hy - math.cos(rad) * ahead,
                    max(top + 0.3, hz - 0.15) if 0.3 < top < hz else hz - 0.15)
    if screen_device(panel):
        top = 0.0
    # a prop lying on a desk or table: its top (CRAB S2P2: the checklist on the workstation desk)
    return hx + math.sin(rad) * ahead, hy - math.cos(rad) * ahead, top if 0.3 < top < hz - 0.1 else hz - below


def _grip_point(prop: str, text: str, pose: Pose, room_m, hold: str = '') -> tuple | None:
    """The middle of a prop held as stated, else as the text says, None for one no sketch draws."""
    return held_at(h, pose, room_m)[1] if (h := in_hand(prop, text, hold=hold)) else None


def _raised_point(panel: dict, prop: str, holder: str, poses: dict[str, Pose], room_m) -> tuple | None:
    """Where the panel's own motion brings a prop up to (its prop_change), the holder on their feet if they stand up."""
    state, pose = panel.get('state') or {}, poses[holder]
    change = next((str(p.get('prop_change') or '') for p in state.get('props') or [] if p.get('name') == prop), '')
    if UNCHANGED.match(change) or how(change) == 'low':
        return None
    act = next((a.get('motion_action') or '' for a in state.get('actors') or [] if a.get('name') == holder), '')
    return _grip_point(prop, change, dataclasses.replace(pose, posture='standing', low=False, rise_m=0.0, body_deg=None)
                       if _STANDS.search(act) else pose, room_m)


def _follow(start: tuple, end: tuple | None, width: float, aspect: tuple[int, int]) -> tuple[tuple, float]:
    """(aim, width) that hold a prop from where it starts to where it is brought, up to a medium close-up; past that,
    from its start on."""
    if not end or (span := math.dist(start, end)) < _MOVED_M:
        return start, width
    tall = max(1.0, aspect[1] / aspect[0])  # frame height over the width asked for
    wide = min(scale_frame_m('MCU', aspect), max(width, span * _ROOM / tall))
    share = min(0.5, wide * tall / _ROOM / 2 / span)
    return tuple(a + (b - a) * share for a, b in zip(start, end)), wide


def _over_shoulder(head, target, room_m, back: float = _SCREEN_BACK_M,
                   side: float = _SCREEN_SIDE_M) -> tuple[float, float, float]:
    """`back` behind someone's head over their right shoulder, on what is before them."""
    hx, hy, hz = head
    n = math.hypot(target[0] - hx, target[1] - hy) or 1.0
    ux, uy = (target[0] - hx) / n, (target[1] - hy) / n
    return (min(room_m[0] - 0.1, max(0.1, hx - ux * back + uy * side)),
            min(room_m[1] - 0.1, max(0.1, hy - uy * back - ux * side)), hz + 0.08)


def _clear_camera(pos, target, width: float, poses: dict[str, Pose], who: str, room_m, room_h: float,
                  aspect: tuple[int, int]) -> Camera:
    """The lens at `pos`, clear of everyone but `who`, holding `width` metres at the target."""
    pos = _unblock(pos, target, poses, room_m, room_h, who)
    fit = math.degrees(2 * math.atan(width / 2 / max(0.2, math.dist(pos, target))))
    return Camera(pos, target, *frame_fovs(max(8.0, fit), aspect, 'short'))


def hands_camera(panel: dict, who: str, poses: dict[str, Pose], room_m, room_h: float, aspect: tuple[int, int]) -> Camera:
    """Someone's hands at work from behind them: beside their head, over their own shoulder, where the hands reach
    (a lens level with the hands films the back)."""
    hx, hy, hz = head = _head(poses[who], room_m)
    rad = math.radians(poses[who].axis_deg)
    ahead, below = _HELD_SCREEN_M
    target = hx + math.sin(rad) * ahead, hy - math.cos(rad) * ahead, hz - below
    return _clear_camera(_over_shoulder(head, target, room_m, *_BY_HEAD_M), target,
                         scale_frame_m(scale_of(panel), aspect) * 1.4, poses, who, room_m, room_h, aspect)


def _screen_camera(panel: dict, device: str, viewer: str, poses: dict[str, Pose], room_m, room_h: float,
                   aspect: tuple[int, int], anchors: dict) -> Camera:
    """Over the viewer's right shoulder onto the screen or prop; a prop on the body from in front of them, a little
    above it, looking down at it."""
    target = _screen_point(panel, device, viewer, poses, anchors)
    kind = _insert_kind(panel, device, viewer)
    # a screen fills a close-up; a hand-sized object (a radio, a checklist) needs the next tighter frame
    width = scale_frame_m(scale_of(panel), aspect) * 1.4 if not kind else \
        scale_frame_m('ECU', aspect) * (1.4 if scale_of(panel) == 'CU' else 0.8)
    if kind in _FRONT_INSERTS:
        target, width = _follow(target, _raised_point(panel, device, viewer, poses, room_m), width, aspect)
        rad = math.radians(poses[viewer].facing_deg)
        ux, uy = math.sin(rad), -math.cos(rad)
        if poses[viewer].posture == 'lying':  # from beside the body, on the side they look to
            along = math.radians(poses[viewer].axis_deg)
            side = 1 if ux * math.cos(along) + uy * math.sin(along) >= 0 else -1
            ux, uy = side * math.cos(along), side * math.sin(along)
        back = max(0.35, width / 2 / math.tan(math.radians(_TIGHT_SHORT_FOV['CU']) / 2))
        pos = (min(room_m[0] - 0.1, max(0.1, target[0] + ux * back)),
               min(room_m[1] - 0.1, max(0.1, target[1] + uy * back)), target[2] + 0.25)
    else:
        pos = _over_shoulder(_head(poses[viewer], room_m), target, room_m)
    return _clear_camera(pos, target, width, poses, viewer, room_m, room_h, aspect)
