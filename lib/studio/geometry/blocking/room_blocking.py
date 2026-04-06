"""Room and outdoor blocking: panel camera from its view, actor positions → frame side, depth, facing."""
import dataclasses
import itertools
import logging
import math
import re

from lib.animation.prompt_builder import own_line
from lib.core.utils import rooftop
from lib.studio.continuity.ledger import area_of, panel_place, stairwell
from lib.studio.geometry.blocking.blocking import (
    Camera, basis, below_frame_props, concealed_props, feet_shot, is_aerial, parse_aspect, part_shot, project, scale_of, sun_line,
)
from lib.studio.geometry.blocking.background_lines import motion_items
from lib.studio.geometry.blocking.camera_cues import _is_profile_request, _is_rear_request
from lib.studio.geometry.blocking.boats import boats, by_boats, masts
from lib.studio.geometry.blocking.camera_rig import (
    _AXIS_GAP, _axis_flipped, _back_to, _faces, _fit_wide, _hold_edge, _line_side, _off_side, aerial_camera,
    panel_camera,
)
from lib.studio.geometry.blocking.formation import with_company
from lib.studio.geometry.blocking.in_frame import _heads, _hidden, _peeks, _seen, _shown, _visible
from lib.studio.geometry.blocking.lens_clearance import _blocked_by, opened, past_masts
from lib.studio.geometry.blocking.mannequins import _head, gaze_target
from lib.studio.geometry.blocking.panel_checks import _CLOSE_SCALES, _over_face, _screened
from lib.studio.geometry.blocking.panel_props import (
    _prop_claim_for_target, door_states, grips, held_props, prop_claims, resting_props, with_doors,
)
from lib.studio.geometry.blocking.place_lines import _light
from lib.studio.geometry.blocking.resting_spots import _carried, placed_bikes
from lib.studio.geometry.blocking.room_model import RoomBlocking, _focus_person, _subject, from_text, view_suffix
from lib.studio.geometry.blocking.screen_inserts import _insert_kind, _screen
from lib.studio.geometry.blocking.street_cars import (
    _CAR_CLEAR_M, _CAR_SKIN_M, _off_car, cabin_of, faces_clear, panel_view, riders, round_company, through_car,
)
from lib.studio.geometry.blocking.traffic import ends, in_focus, traffic
from lib.studio.geometry.blocking.travel import _WENT_M, across, carried_way, reverses
from lib.studio.geometry.blocking.view_choice import (
    SIDE_VIEWS, _end_view, _framed_by_camera, _pov, _pov_of, _snap_depth_station, _tight, _wants_landmark, axial,
    facing_view, open_view, panned_view, requested_view, usable_views,
)
from lib.studio.geometry.positions import seating
from lib.studio.geometry.positions.positions import _HEAD_TURN_DEG, Pose, _deg, _resolve_core, location_anchors, resolve
from lib.studio.geometry.positions.room_solids import match_anchor
from lib.studio.geometry.positions.spatial_claims import _chest_way
from lib.studio.geometry.positions.people_names import names_person, persons_named
from lib.studio.continuity.ledger import terrain
from lib.studio.geometry.render3d.held import EMPTY_HANDS, Held
from lib.studio.geometry.rooms.room_height import resolve_room_height_m
from lib.studio.geometry.rooms.room_models import animal_size_m
from lib.studio.geometry.rooms.street_links import arms
from lib.studio.geometry.vehicles.car_people import scene_cast
from lib.studio.geometry.views.view_catalog import _OUTDOOR_VIEW_SUFFIXES, ROOFTOP_EDGE_VIEWS
from lib.studio.geometry.views.view_geometry import view_camera

logger = logging.getLogger(__name__)

_WIDER = {'ECU': 'CU', 'CU': 'MCU', 'MCU': 'MS'}  # a tight scale too tight for whom must_show needs
_REACH_M = 1.2  # within it of the subject, someone the frame must hold widens a close shot to take them in
_HIDES_M = 0.35  # a nearer framed person within this of the line of sight to another's head hides it
# What makes a being one the human mannequin cannot stand in for, read from the opening of its ref description
# (what it is, not what it holds: a hovering bowl in a hand is no airborne actor).
_OUTSIZED = re.compile(r'\b(?:colossal|gigantic|towering|titanic|airborne|levitating|hovering|floating in the air)\b'
                       r'|\b(?:[3-9]|[1-9]\d+)(?:[.,]\d+)?\s*(?:[–-]\s*\d+(?:[.,]\d+)?\s*)?m(?:etres|eters)?\s+tall\b', re.I)
_OUTSIZED_HEAD_CHARS = 300
_CROWDS = r'(?:crowd|throng|mob|onlookers|spectators|audience|congregation)\b'
_CROWD_NAME = re.compile(rf'\b{_CROWDS}', re.I)
_CROWD_DESC = re.compile(rf'^\W*(?:an?\s+|the\s+)?(?:[\w-]+\s+){{0,3}}{_CROWDS}', re.I)  # a crowd, not one person in it

DUTCH_DEG = 10.0


def storey_line(storey: int) -> str:
    """The storey of a stairwell a panel is on (prompts.STOREYS): the flights are every storey's, the plate is not."""
    plate = f'the plate beside the storey door reads {storey}' if storey >= 1 else 'a basement: no plate, bare walls'
    return f'Storey: floor {storey} of the stairwell, its flights the same as every storey\'s; {plate}.'


def gravity_line(panel: dict) -> str:
    """How to read the mannequins of a weightless panel; '' where bodies stand and sit by their weight."""
    return ("Gravity: weightless. Each mannequin fixes a person's place, height and facing only: draw them floating "
            "there, tilted as the action has it, feet on nothing.") \
        if (panel.get('state') or {}).get('gravity') == 'weightless' else ''


def outsized(info: dict | None) -> bool:
    """What one actor's body cannot stand in for: `human_scale: false` on its ref, else a name or a description
    opening that makes it a crowd, colossal, airborne or 3 m and taller."""
    info = info or {}
    if isinstance(info.get('human_scale'), bool):
        return not info['human_scale']
    head = (info.get('visual_desc') or '')[:_OUTSIZED_HEAD_CHARS]
    return bool(_OUTSIZED.search(head) or _CROWD_NAME.search(info.get('name') or '') or _CROWD_DESC.search(head))


_LINE_REACH_M = 4.0  # a single of someone looking at a partner this close keeps their 180° line
_TALK_REACH_M = 10.0  # two in frame farther apart than this are no two-shot: no line of theirs picks the view

CARRIED = 'lost_and_found'  # marks a state prop or actor lost_found.dress put into the panel
PINNED = 'pinned'  # an actor's fixed spot from lost_found.dress: {x, y, facing_deg, face_down}
SPOT = 'spot'  # a carried prop's sketch spot from lost_found.dress, {x, y, yaw}: one for all its panels
_WIDE_STREET = ('EWS', 'WS', 'MWS')  # the scales whose lens keeps _CAR_CLEAR_M off the car


def _intent(panel: dict) -> tuple[frozenset, frozenset]:
    """(whom the camera is built on, whom it keeps unseen): the people the primary and secondary focus targets name or
    whose prop they name, plus must_show; without must_show (an older Pass 1A answer or metadata), or when that names
    nobody (a close shot on a prop nobody holds), the authored in_frame flags. must_hide wins over all."""
    state = panel.get('state') or {}
    names = {a['name'] for a in state.get('actors') or [] if a.get('name')}
    hide = frozenset(state.get('must_hide') or ()) & names
    show = set(state['must_show']) if 'must_show' in state else {
        a['name'] for a in state.get('actors') or [] if a.get('in_frame') and a.get('name')}
    focus = (panel.get('drama_requirements') or {}).get('focus_priority') or {}
    props = {str(p.get('name') or '').lower() for p in state.get('props') or []}
    for target in (focus.get('primary_target'), focus.get('secondary_target')) if isinstance(focus, dict) else ():
        text = str(target or '')
        claim = _prop_claim_for_target(panel, text)
        # a prop's name names nobody: 'Martin-Descartes-Essay' on the tutor's screen is no shot of Martin (Learning S1P3)
        show |= {claim.holder} if claim and claim.holder else set()
        show |= set(() if text.lower() in props else persons_named(text, names))
    show |= _framed_by_camera(panel, names)
    # Doppelganger S1P2: a CU on the tablet lying on the table, must_show []: no camera, nobody placed
    show = (show & names) or {a['name'] for a in state.get('actors') or [] if a.get('in_frame') and a.get('name')}
    return frozenset(show & names) - hide, hide


def _required(panel: dict) -> frozenset:
    """Whom a close shot must hold even at a wider scale: the primary focus and must_show (without it, the authored
    in_frame flags). A secondary target or a partner camera_position names is whom the subject reacts to: a pivot's ECU
    widened for one became the next panel's two-shot."""
    state = panel.get('state') or {}
    names = {a['name'] for a in state.get('actors') or [] if a.get('name')}
    stated = state['must_show'] if 'must_show' in state else [
        a['name'] for a in state.get('actors') or [] if a.get('in_frame') and a.get('name')]
    focus = (panel.get('drama_requirements') or {}).get('focus_priority') or {}
    primary = str((focus.get('primary_target') if isinstance(focus, dict) else focus) or '')
    return (names & {*(stated or ()), *persons_named(primary, names)}) - frozenset(state.get('must_hide') or ())


def _camera_input(panel: dict, show: frozenset) -> dict:
    """The panel with in_frame = the camera's input set: _subject, _group, the over-the-shoulder and the wide-shot fit
    choose from these people only."""
    actors = panel.get('state', {}).get('actors', [])
    return {**panel, 'state': {**panel.get('state', {}),
                               'actors': [{**a, 'in_frame': a.get('name') in show} for a in actors]}}


def _derived_framing(panel: dict, shot: tuple, poses: dict[str, Pose], room_m, show: frozenset,
                     hide: frozenset, suffix: str) -> frozenset:
    """Who is in frame: the intended people the camera shows (all of them when it shows none: then the view is
    wrong, not the intent) and anyone else it shows by head, chest or a body at the frame edge, or past whoever covers
    their head (_peeks) — not the over-the-shoulder partner nor whom camera_position names (a POV) — never a must_hide
    person. An indoor aerial is rendered from its text camera: its intent stands."""
    intent = show & set(poses)
    if from_text(panel, suffix):
        return intent
    shown = {n for n in poses if _shown(shot, poses, [n], room_m)}
    alone = scale_of(panel) == 'ECU' and shot[0].hfov < shot[0].vfov  # a portrait ECU: scraps beside a neck
    text = (panel.get('camera_position') or '').lower()
    return frozenset(((intent & shown) or intent)  # anyone else only in sight: not the couple behind his back (S5P2)
                     | {n for n in shown - intent if n != shot[3] and not _pov_of(n, text)
                        and (_in_seat(poses[n]) or _visible(shot, poses, [n], room_m)
                             or not alone and _peeks(shot[0], n, poses, room_m))}) - hide


def _in_seat(pose: Pose) -> bool:
    """A rider of a car seen from the street: covered or not, their seat is drawn taken, never an empty wheel."""
    return bool(pose.rides) and pose.posture == 'seated'


def panel_blocking(panel: dict, scene: dict | None, lookup, aspect: str = '9:16') -> RoomBlocking | None:
    """The panel's shot, its background the view its final lens looks along (panned_view), unless camera_position names one."""
    b = _same_way(panel, scene, lookup, aspect, _clear_blocking(panel, scene, lookup, aspect))
    if not b or b.aerial or b.screen or f'{b.location}-{b.suffix}'.lower() in (panel.get('camera_position') or '').lower():
        return b
    view = panned_view(b.location, b.suffix, b.camera, b.anchors, lookup, [b.poses[n].metres(b.room_m) for n in b.framed])
    return b if view == b.suffix else dataclasses.replace(
        b, suffix=view, turned=None if view == b.asked else b.turned or 'has its lens panned off its heading')


def _same_way(panel: dict, scene: dict | None, lookup, aspect: str, b: RoomBlocking | None) -> RoomBlocking | None:
    """b, unless its camera has the subject, still going the way the panel before showed, cross the frame the other way:
    then the view that keeps their side and everyone b shows, its camera off the station the panel names (Dopusk S4P2:
    the pole he had ridden past saw his back, and the one profile left was from across the road). A shot past a
    shoulder, of a screen, or of a view camera_position names stays."""
    who = _subject(panel, b.poses) if b else None
    if not b or b.aerial or b.screen or b.ots or b.pov or who not in b.framed \
            or f'{b.location}-{b.suffix}'.lower() in (panel.get('camera_position') or '').lower() \
            or not reverses(b.camera, carried := carried_way(panel, scene, who, b.poses[who], b.anchors)):
        return b
    plain, others = {**panel, 'camera_position': '', 'camera_anchor': ''}, (panel.get('location_references') or [])[1:]
    ahead = view_camera(b.asked or b.suffix, b.anchors)[2:]
    shots = [_clear_blocking(plain | {'location_references': [f'{b.location}-{s}', *others]}, scene, lookup, aspect)
             for s in usable_views(b.location, b.suffix, lookup)]
    kept = [s for s in shots if s and b.framed <= s.framed and not reverses(s.camera, carried)]
    if not kept:
        return b
    best = min(kept, key=lambda s: (not across(s.camera, carried[0]), -math.sumprod(ahead, basis(s.camera)[0][:2])))
    return dataclasses.replace(best, asked=b.asked or b.suffix, turned=f"turns {who}'s way across the frame round")


def _clear_blocking(panel: dict, scene: dict | None, lookup, aspect: str) -> RoomBlocking | None:
    """_blocking, less a camera station or a view that leaves the focus behind a thing of the place or another body when
    the view's own camera (Unforgiven S1P4: 'at [far-wall]' filmed the boulders, not the pony shot down past them), else
    another view of the place, sees them."""
    b = _blocking(panel, scene, lookup, aspect)
    who = _focus_person(panel, b.poses) if b else None

    def hidden(shot: RoomBlocking) -> list[str]:
        return _screened(shot, who) or _over_face(shot, who)
    if not b or b.screen or who not in b.framed or not (by := hidden(b)):
        return b
    plain = {**panel, 'camera_position': '', 'camera_anchor': ''}
    must = {n for n in (panel.get('state') or {}).get('must_show') or () if n in b.framed} | {who}
    place, *others = panel.get('location_references') or ['']
    ahead = view_camera(b.suffix, b.anchors)[2:]
    views = sorted((s for s in usable_views(b.location, b.suffix, lookup) if s != b.suffix and view_suffix(place)),
                   key=lambda s: -math.sumprod(ahead, view_camera(s, b.anchors)[2:]))
    best = b
    for view in (b.suffix, *views):  # its own camera, then the nearest heading that keeps the most of the people
        shot = _blocking(plain | {'location_references': [f'{b.location}-{view}', *others]}, scene, lookup, aspect)
        if shot and must <= shot.framed and not hidden(shot) \
                and (best is b or len(shot.framed & b.framed) > len(best.framed & b.framed)):
            best = dataclasses.replace(shot, asked=b.asked or b.suffix, turned=(shot.turned or b.turned) if view == b.suffix
                                       else f"hides {who} behind {', '.join(by)}")
            if b.framed <= best.framed:
                break
    return best


_PROFILE_COS = math.cos(math.radians(45))  # a profile is seen within 45° of side-on


def profile_view(panel: dict, suffix: str, poses: dict[str, Pose], base: str, lookup, anchors: dict, ratio, framed: list[str]) -> str | None:
    """The view whose camera films an asked close profile side-on, never past the shoulder, and loses nobody the panel's
    own view must show: that one, else the one that shows the most people, then the most side-on; None when no profile is asked or none does (Unforgiven-v3 S1P9: Ned at his rifle was
    turned to the view most at his face, down the barrel)."""
    who, room_m = _subject(panel, poses), tuple(anchors['room_m'])
    if not _is_profile_request(panel) or scale_of(panel) not in _CLOSE_SCALES | {'MS'} or who not in poses \
            or poses[who].posture == 'lying' or _screen(panel, poses) or _pov(panel, who, poses, anchors):
        return None
    room_h, turn = resolve_room_height_m(anchors)[0], math.radians(poses[who].facing_deg)
    stated = (panel.get('state') or {}).get('must_show') or ()
    names = [who, *(n for n in framed if n in stated and n != who)] if scale_of(panel) in ('CU', 'ECU') else framed
    shots = {s: panel_camera(panel, s, poses, room_m, room_h, ratio, anchors)
             for s in dict.fromkeys((suffix, *usable_views(base, suffix, lookup)))}
    found = []
    for s, shot in shots.items():
        fx, fy, _ = basis(shot[0])[0]
        off = abs(fx * math.sin(turn) - fy * math.cos(turn)) / (math.hypot(fx, fy) or 1.0)
        if off <= _PROFILE_COS and not _back_to(shot[0], poses[who], room_m) and _shown(shot, poses, [who], room_m) \
                and _shown(shot, poses, names, room_m) >= _shown(shots[suffix], poses, names, room_m) \
                and not _hidden(shot[0], poses, framed, room_m, shot[3]):
            found.append((s != suffix, -_shown(shot, poses, framed, room_m), round(off, 3), s))
    return min(found)[-1] if found else None


def _ridden_on(panel: dict, scene: dict | None, poses: dict[str, Pose], anchors: dict) -> dict[str, Pose]:
    """Riders whose text names no way but the spot they have reached keep the way they rode there from the scene's last
    panel at this place, the head turned to their gaze: a look back at the shoulder turned the bike round (Dopusk S3P2)."""
    actors = {a['name']: a for a in panel['state'].get('actors') or [] if a.get('name') in poses and poses[a['name']].bike}
    if not actors or not scene or panel['state'].get('time_cut'):
        return {}
    earlier = itertools.takewhile(lambda p: p.get('panel_index') != panel.get('panel_index'), scene.get('panels') or [])
    here = [p for p in earlier if area_of(panel_place(p, scene)) == area_of(panel_place(panel, scene))]
    before, room_m, out = resolve(here[-1], anchors) if here else {}, anchors['room_m'], {}
    for name in actors.keys() & before.keys():
        (x, y), (x0, y0) = poses[name].metres(room_m), before[name].metres(room_m)
        if before[name].bike and math.dist((x, y), (x0, y0)) > _WENT_M and not _chest_way(actors[name], anchors, room_m, x, y):
            way, turn = _deg(x - x0, y - y0), poses[name].facing_deg
            aside = max(-_HEAD_TURN_DEG, min(_HEAD_TURN_DEG, (turn - way + 180) % 360 - 180))
            out[name] = dataclasses.replace(poses[name], body_deg=way, facing_deg=(way + aside) % 360)
    return out


def _blocking(panel: dict, scene: dict | None, lookup, aspect: str) -> RoomBlocking | None:
    """None outside anchored rooms/outdoor locations or when no intended actor resolves. The camera is built on the
    intent (_intent); who is drawn is derived from it (_derived_framing)."""
    (show, hide), required = _intent(panel), _required(panel)
    hidden = concealed_props(panel)
    panel = _camera_input(panel, show)
    panel['state']['props'] = [p for p in panel['state'].get('props') or [] if p.get('name') not in hidden]
    ref = panel_view(panel, scene, lookup)
    suffix = view_suffix(ref)
    anchors = location_anchors(ref, lookup) if suffix else None
    if not anchors:
        return None
    anchors = with_doors(anchors, doors := door_states(panel, anchors))
    actors = panel.get('state', {}).get('actors', [])
    resolved = _resolve_core(panel, anchors)
    poses = resolved[0] | _ridden_on(panel, scene, resolved[0], anchors)
    poses |= {  # a body lies where it fell (lost_found.dress), not beside whom the text names
        a['name']: Pose(p['x'], p['y'], p['facing_deg'], 'lying', None, 'pinned', face_down=(down := p.get('face_down', False)), prone=down,
                        animal=animal_size_m(a['name'], lying=True))
        for a in panel.get('state', {}).get('actors', []) if (p := a.get(PINNED))}
    unplaced = tuple(a['name'] for a in actors if a.get('name') in poses
                     and outsized(lookup(a.get('visual_ref') or '') or lookup(a['name'])))
    poses = {n: p for n, p in poses.items() if n not in unplaced}
    groups = {a['name']: n for a in actors if a.get('name') in poses and (n := max(
        (lookup(r) or {}).get('headcount') or 1 for r in (a.get('visual_ref') or '', a['name']))) > 1}
    poses |= {a['name']: with_company(a['name'], poses[a['name']], groups[a['name']], f"{a.get('position')}; {a.get('pose')}", poses, anchors,
                                         a.get('formation') or '')
              for a in actors if a.get('name') in groups}
    base = ref.rsplit(f'-{suffix}', 1)[0]
    seated, car = riders(panel, scene, lookup, base, anchors, poses)
    poses |= seated
    afloat = boats(panel, anchors, lookup, poses)
    poses |= by_boats(panel, afloat, poses, tuple(anchors['room_m'][:2]))
    cabin = cabin_of(car[0], lookup, tuple(anchors['room_m'])) if car else None
    if not any(a.get('in_frame') and a.get('name') in poses for a in actors) \
            and not any(in_focus(panel, n) for n, *_ in traffic(panel, anchors, lookup, poses, ridden=car)):
        return None
    room_m = tuple(anchors['room_m'])
    room_h, _ = resolve_room_height_m(anchors)
    ratio = parse_aspect(aspect)
    if suffix in SIDE_VIEWS and axial(base, lookup):
        suffix = _end_view(panel, poses, base, lookup, anchors)
    elif suffix in _OUTDOOR_VIEW_SUFFIXES - ROOFTOP_EDGE_VIEWS.keys() and rooftop(base):  # aerial or a street view
        suffix = _end_view(panel, poses, base, lookup, anchors, 'View-Primary')
    own = suffix = requested_view(panel, suffix, poses, base, lookup, anchors) or suffix
    framed = [a['name'] for a in actors if a.get('in_frame') and a.get('name') in poses]
    must = [n for n in dict.fromkeys([*((panel.get('state') or {}).get('must_show') or []),
                                      *sorted(_framed_by_camera(panel, set(poses)))]) if n in framed]
    aerial = is_aerial(panel) and suffix in _OUTDOOR_VIEW_SUFFIXES  # over everyone: no face to turn to
    profile = None if aerial else profile_view(panel, suffix, poses, base, lookup, anchors, ratio, framed)
    faced = own if aerial else profile or facing_view(panel, suffix, poses, base, lookup, anchors, ratio)
    suffix = own if aerial else open_view(panel, faced, poses, base, lookup, anchors, ratio)
    shot = panel_camera(panel, suffix, poses, room_m, room_h, ratio, anchors)
    screen = _screen(panel, poses)
    if suffix != own and not screen:
        # the face, unless that loses someone else the panel's own view shows; a close shot only a must_show person
        kept = shot, panel_camera(panel, own, poses, room_m, room_h, ratio, anchors)
        stated = (panel.get('state') or {}).get('must_show') or ()
        names = [n for n in framed if n in stated] if scale_of(panel) in ('CU', 'ECU') else framed
        if _shown(kept[0], poses, names, room_m) < _shown(kept[1], poses, names, room_m):
            suffix, shot = own, kept[1]
    who = _subject(panel, poses)
    pov = _pov(panel, who, poses, anchors) if not screen else None
    turned = (None if suffix == own else f"sees {who} only through a wall" if suffix != faced
              else f"does not look past {who} at {pov[1]}" if pov
              else f"does not see {screen[0]} on {screen[1]}'s body"
              if screen and _insert_kind(panel, *screen) == 'worn'
              else f"does not see {screen[0]} in {screen[1]}'s hands"
              if screen and _insert_kind(panel, *screen) == 'held'
              else f"does not look the way {screen[1]} reads {screen[0]}" if screen
              else f"does not keep what {who} looks at behind them"
              if poses[who].landmark and _wants_landmark(panel, poses[who], anchors)
              else f"does not see {who} in profile" if profile else f"does not see {who}'s face")
    focus = _focus_person(panel, poses)
    lost = focus in framed and _seen(shot[0], poses, framed, room_m) and not _shown(shot, poses, [focus], room_m)
    # Learning S3P1: the lecturer, must_show, behind a View-Center-To-Entrance camera that saw only Martin's back; a
    # close shot widens its scale to hold them instead (_WIDER). The people all around someone filmed from behind turn no view
    rear = _is_rear_request(panel)
    dropped = [n for n in must if not _shown(shot, poses, [n], room_m) and not (rear and poses[n].surrounds)] \
        if scale_of(panel) not in _WIDER else []
    if not screen and not feet_shot(panel) and (lost or dropped or not _seen(shot[0], poses, framed, room_m)):
        # shown uncovered: a view behind the Netman 'framed' the Swordsman and the couple his back hid (Sevens S5P2)
        seeing = [(_visible(c, poses, must, room_m), n - _hidden(c[0], poses, framed, room_m, c[3]), s, c)
                  for s in usable_views(base, suffix, lookup) if s != suffix
                  and (n := _seen((c := panel_camera(panel, s, poses, room_m, room_h, ratio, anchors))[0],
                                  poses, framed, room_m)) and not (lost and not _shown(c, poses, [focus], room_m))
                  and not (dropped and _visible(c, poses, must, room_m) <= len(must) - len(dropped))]
        _, _, fdx, fdy = view_camera(suffix, anchors)
        if seeing:  # most must_show, then most people seen; a group's faces (Pari S2P3: a view of four backs); the same
            # heading first, so the frame keeps its direction (one person from behind may be the shot); then faces
            faces = lambda c: _faces(c[0], poses, framed, room_m)
            *_, suffix, shot = min(seeing, key=lambda t: (-t[0], -t[1], -faces(t[3]) if len(framed) > 1 else 0,
                                                          view_camera(t[2], anchors)[2:] != (fdx, fdy), -faces(t[3])))
            turned = (f"does not frame {focus}" if lost else f"does not frame {', '.join(dropped)}" if dropped
                      else "has nobody in frame (everyone is behind its camera)")
        elif not lost:
            logger.warning(f"    ⚠️  {base}: no view frames {', '.join(framed)}; the panel shows none of them")
    elif len(framed) >= 2 and not _tight(panel, poses, scale_of(panel), _subject(panel, poses), room_m) \
            and (covered := _hidden(shot[0], poses, framed, room_m, shot[3])
                 or car and not faces_clear(shot, poses, framed, room_m, cabin)):  # by a driver nobody asked for, by half a face
        # a group shot down the line between them: one body covers another. The view that shows the most of them
        # uncovered, then the one on the entrance camera's side of their line (as over-the-shoulders keep it)
        mid, side = _pair_side(framed, poses, room_m)

        def clear(c) -> int:
            return _seen(c[0], poses, framed, room_m) - _hidden(c[0], poses, framed, room_m, c[3]) \
                - sum(cabin.covers(c[0].position, poses[n], room_m) for n in framed if cabin)

        def rounded(c) -> tuple | None:
            return round_company(c, car[0], poses, framed, who, room_m, cabin) if car and who in poses else None

        swung = rounded(shot)
        best = None if swung else min(((s, c) for s in usable_views(base, suffix, lookup) if s != suffix
                    for c in [panel_camera(panel, s, poses, room_m, room_h, ratio, anchors)] for c in [rounded(c) or c]
                    # past the headrests from behind the car, everyone is clear and nobody has a face
                    if not cabin or _faces(c[0], poses, framed, room_m) >= _faces(shot[0], poses, framed, room_m)),
                   key=lambda t: (-clear(t[1]), -_heads(t[1][0], poses, framed, room_m), -sum((p - m) * n for p, m, n in zip(t[1][0].position, mid, side))),
                   default=None)
        if swung:
            shot = swung
        elif best and clear(best[1]) > clear(shot):
            suffix, shot = best
            turned = f"hides {int(covered)} of {', '.join(framed)} behind another"
    pair = sorted(n for n in framed if _shown(shot, poses, [n], room_m))
    talking = len(pair) == 2 and (gaze_target(pair[0], poses, room_m) == pair[1]
                                  or gaze_target(pair[1], poses, room_m) == pair[0]) \
        and math.dist(*(poses[n].metres(room_m) for n in pair)) <= _TALK_REACH_M
    # a view camera_position names outright stays, though it films two at a car from across it
    asked_view = f'{base}-{suffix}'.lower() in (panel.get('camera_position') or '').lower()
    if talking and not (car and asked_view) and not screen and not shot[3] and not _pov(panel, who, poses, anchors) \
            and _axis_flipped(shot[0], *pair, poses, room_m):
        _, _, fdx, fdy = view_camera(suffix, anchors)
        kept = [(s, c) for s in usable_views(base, suffix, lookup) if s != suffix
                for c in [panel_camera(panel, s, poses, room_m, room_h, ratio, anchors)]
                if not c[3] and _shown(c, poses, pair, room_m) >= 2 and not _axis_flipped(c[0], *pair, poses, room_m)
                and abs(project(c[0], _head(poses[pair[0]], room_m, 0.3))[0]
                        - project(c[0], _head(poses[pair[1]], room_m, 0.3))[0]) >= _AXIS_GAP  # one not behind the other
                # nor a head behind the other's body: Sevens.07 S5P5 took the view past Frelaine's back, standing,
                # that hid Janet seated as she fired
                and _hidden(c[0], poses, pair, room_m) <= _hidden(shot[0], poses, pair, room_m)
                and _faces(c[0], poses, pair, room_m) >= _faces(shot[0], poses, pair, room_m)]
        if kept:  # the nearest heading on the master side of the line
            suffix, shot = max(kept, key=lambda t: sum(p * q for p, q in zip(view_camera(t[0], anchors)[2:], (fdx, fdy))))
            turned = f"crosses the line between {pair[0]} and {pair[1]}"
        else:
            logger.info(f"    {base}: the camera crosses the line between {pair[0]} and {pair[1]}; no view keeps it")
    if talking and who in pair and not asked_view and not screen and not shot[3] and not _is_rear_request(panel) \
            and not _pov(panel, who, poses, anchors) and _back_to(shot[0], poses[who], room_m) \
            and scale_of(panel) == 'MS':
        # a two-shot over the back of the one it is about (Sevens.07 S2P11): a view that shows both faces
        _, _, fdx, fdy = view_camera(suffix, anchors)
        kept = [(s, c) for s in usable_views(base, suffix, lookup) if s != suffix
                for c in [panel_camera(panel, s, poses, room_m, room_h, ratio, anchors)]
                if not c[3] and not any(_back_to(c[0], poses[n], room_m) for n in pair)
                and _shown(c, poses, framed, room_m) >= _shown(shot, poses, framed, room_m)
                and _hidden(c[0], poses, framed, room_m) <= _hidden(shot[0], poses, framed, room_m)
                and not _axis_flipped(c[0], *pair, poses, room_m)]
        if kept:
            suffix, shot = max(kept, key=lambda t: sum(p * q for p, q in zip(view_camera(t[0], anchors)[2:], (fdx, fdy))))
            turned = f"sees {who}'s back"
    partner = gaze_target(who, poses, room_m) if who in poses else None
    if partner and not screen and shot[3] in (None, partner) and (shot[3] or not _seen(shot[0], poses, [partner], room_m)) \
            and _tight(panel, poses, scale_of(panel), who, room_m) and not _pov(panel, who, poses, anchors) \
            and _off_side(shot[0], who, partner, poses, room_m) \
            and math.dist(poses[who].metres(room_m), poses[partner].metres(room_m)) <= _LINE_REACH_M:
        # a single of a speaker whose partner is off-frame: shot and reverse on the master side, as two-shots keep it
        _, _, fdx, fdy = view_camera(suffix, anchors)
        kept = [(s, c) for s in usable_views(base, suffix, lookup) if s != suffix
                for c in [panel_camera(panel, s, poses, room_m, room_h, ratio, anchors)]
                if c[3] in (None, partner) and not _off_side(c[0], who, partner, poses, room_m)
                and _shown(c, poses, [who], room_m) and _faces(c[0], poses, [who], room_m)
                and _shown(c, poses, framed, room_m) >= _shown(shot, poses, framed, room_m)
                and _hidden(c[0], poses, framed, room_m, c[3]) <= _hidden(shot[0], poses, framed, room_m, shot[3])]
        if kept:  # the nearest heading on the master side that still sees the face
            suffix, shot = max(kept, key=lambda t: sum(p * q for p, q in zip(view_camera(t[0], anchors)[2:], (fdx, fdy))))
            turned = f"crosses the line between {who} and {partner}"
        else:
            logger.debug(f"    {base}: the single of {who} crosses the line to {partner}; no view keeps it and the face")

    def given_away(c: tuple) -> list[str]:
        """The must_hide people a shot shows, none a thing of the place covers."""
        drawn = RoomBlocking(base, suffix, c[0], poses, room_m, room_h, anchors, None, ratio, 0.0, hidden=hide)
        return sorted(n for n in hide & set(poses) if _shown(c, poses, [n], room_m) and not _screened(drawn, n))
    if seen := given_away(shot):
        # a reveal: the view that keeps every must_hide person out and shows the most of the intended
        clear_of = [(s, c) for s in usable_views(base, suffix, lookup) if s != suffix
                    for c in [panel_camera(panel, s, poses, room_m, room_h, ratio, anchors)]
                    if not given_away(c) and _shown(c, poses, framed, room_m) >= _shown(shot, poses, framed, room_m)]
        if clear_of:
            suffix, shot = max(clear_of, key=lambda t: _shown(t[1], poses, framed, room_m))
            turned = f"shows {', '.join(seen)}, whom the story keeps unseen"
    who = _subject(panel, poses)
    asks = f'{base}-{suffix}'.lower() in (panel.get('camera_position') or '').lower()  # this view, by name: it stays
    if car and who in poses and not asks and scale_of(panel) not in _CLOSE_SCALES and not any(_in_seat(poses[n]) for n in show & set(poses)) \
            and through_car(shot[0], poses[who], car[0], room_m):
        # people beside the car, no rider in the shot: filmed from their side, the car behind them. A close lens may
        # stand in the open door (_off_car)
        _, _, fdx, fdy = view_camera(suffix, anchors)
        clear_of = [(s, c) for s in usable_views(base, suffix, lookup) if s != suffix
                    for c in [panel_camera(panel, s, poses, room_m, room_h, ratio, anchors)]
                    if not any(through_car(c[0], poses[n], car[0], room_m) for n in framed)
                    and not given_away(c)
                    and _visible(c, poses, framed, room_m) >= _visible(shot, poses, framed, room_m)
                    and _faces(c[0], poses, framed, room_m) >= _faces(shot[0], poses, framed, room_m)]
        if clear_of:  # on the pair's side of their line; then the most opposed heading keeps the shot's profile or front
            suffix, shot = min(clear_of, key=lambda t: (talking and _axis_flipped(t[1][0], *pair, poses, room_m), sum(
                p * q for p, q in zip(view_camera(t[0], anchors)[2:], (fdx, fdy)))))
            turned = f'films {who} through the car'
        else:
            logger.info(f'    {base}: the car stands before {who}; no view clears it')
    if afloat and who in poses and _tight(panel, poses, scale_of(panel), who, room_m):
        shot = (past_masts(shot[0], _head(poses[who], room_m), masts(afloat, room_m), poses, room_m, who), *shot[1:])
    drawn = _derived_framing(panel, shot, poses, room_m, show, hide, suffix)
    # someone the frame must hold within arm's reach of the subject (a hug, a kiss): a wider scale, not a frame
    # without them (Learning S3P8: an ECU of Martin in his father's hug left the father out). One farther off stays
    # out, a conflict as before: an ECU does not become a room. Only the _required: every run alike
    who = _subject(panel, poses)
    near = {n for n in required & set(poses) if who in poses
            and math.dist(poses[n].metres(room_m), poses[who].metres(room_m)) <= _REACH_M}
    if near - drawn and scale_of(panel) in _WIDER and not screen:
        wide, scale = panel, scale_of(panel)
        while scale in _WIDER:
            scale = _WIDER[scale]
            wide = {**wide, 'scale': scale, 'drama_requirements': {**(wide.get('drama_requirements') or {}),
                                                                   'shot_scale': scale}}
            trial = panel_camera(wide, suffix, poses, room_m, room_h, ratio, anchors)
            # never at the cost of the subject: a two-shot past Stenton's back hid Zhanet's face (Shekley S8P3)
            if not near - (seen := _derived_framing(wide, trial, poses, room_m, show, hide, suffix)) \
                    and not _blocked_by(trial[0].position, _head(poses[who], room_m), poses, room_m, who):
                panel, shot, drawn = wide, trial, seen
                break
    if car and not aerial:
        shot = _off_car(shot, car[0][3], car[0][2], room_m, poses, _subject(panel, poses),
                        _CAR_CLEAR_M if scale_of(panel) in _WIDE_STREET else _CAR_SKIN_M)
        drawn = _derived_framing(panel, shot, poses, room_m, show, hide, suffix)
    moving = traffic(panel, anchors, lookup, poses, shot[0].position, who, car)
    if (focused := tuple(c for c in moving if aerial or in_focus(panel, c[0]))) and (scale_of(panel) == 'WS' or not who):
        held = [poses[n] for n in drawn] + ends(focused, room_m)
        shot = (aerial_camera(panel, suffix, held, room_m, ratio, anchors) if aerial
                else _fit_wide(shot[0], held, room_m, ratio), *shot[1:])
        drawn = _derived_framing(panel, shot, poses, room_m, show, hide, suffix)
    if scale_of(panel) in ('WS', 'MS') and not aerial and not screen:
        meant = frozenset(n for n in drawn - {who, shot[3]} if n in show or _in_seat(poses[n]))
        held = (_hold_edge(shot[0], poses, meant, drawn, required, room_m), *shot[1:])
        if held != shot and not given_away(held):
            shot, drawn = held, _derived_framing(panel, held, poses, room_m, show, hide, suffix)
    camera, note, cut, ots = shot
    snapped = _snap_depth_station(base, suffix, camera.position, anchors, room_h, lookup,
                                  poses[who].metres(room_m) if who in poses and scale_of(panel) in _CLOSE_SCALES
                                  else None)
    if snapped != suffix:
        if turned is None:
            turned = f'camera dollied to y={camera.position[1]:.1f}m, matching depth station {snapped}'
        suffix = snapped
    poses = opened(poses, camera.position, [n for n in framed if n in drawn], room_m)
    forward = camera.target[0] - camera.position[0], camera.target[1] - camera.position[1]
    sun = sun_line(forward, _light(panel, scene, ref), anchors.get('sun'), terrain(ref, lookup)[1]) \
        if suffix in _OUTDOOR_VIEW_SUFFIXES else ''
    ridden = {p.mount for p in poses.values()}
    bikes = tuple(k for k in placed_bikes(panel, anchors, poses, lookup) if k[0] not in ridden)
    placed = {n for n, *_ in (*car, *bikes)} | ridden
    return RoomBlocking(base, suffix, camera, poses, room_m, room_h, anchors, note, ratio, cut, ots,
                        part_shot(panel) or scale_of(panel),
                        frozenset(poses) - drawn - {ots}, unplaced, turned if suffix != own else None, screen, tuple(doors.items()), sun,
                        DUTCH_DEG if (panel.get('drama_requirements') or {}).get('camera_angle') == 'Dutch-angle' else 0.0,
                        resting_props(panel.get('state', {}), anchors), tuple(below_frame_props(panel)),
                        tuple(sorted({*scene_cast(panel, scene), *poses})),
                        framed=drawn, unseen=hide, asked=own, insert=_insert_kind(panel, *screen) if screen else '',
                        pov=f"{who} → {pov[1]}" if pov and _pov_camera(shot[0], poses[who], pov, room_m) else '',
                        carried=tuple(c for c in _carried(panel, anchors, lookup) if c[0] not in placed) + bikes + car,
                        aerial=aerial, traffic=moving, boats=afloat, held=held_props(panel, anchors), needed=frozenset(i['id'] for i in motion_items(panel, anchors).values()),
                        audience=tuple(seating.audience(anchors, room_m, ((scene or {}).get('background_activity') or {})
                                                        .get('density', ''), [q.metres(room_m) for q in poses.values()])),
                        storey=storey_line(s) if isinstance(s := panel.get('state', {}).get('storey'), int)
                        and stairwell(ref, lookup) else '',
                        gravity=gravity_line(panel),
                        mentioned=_mentioned(panel, frozenset(poses) - drawn), resolved=resolved,
                        arms=arms(base, anchors, scene, lookup),
                        groups=tuple(groups.items()),
                        grips=_grips(panel, anchors, poses, lookup),
                        **_parallel_actions(panel, camera, poses, drawn, anchors, room_h))


def _grips(panel: dict, anchors: dict, poses: dict[str, Pose], lookup) -> tuple[tuple[str, Held], ...]:
    """panel_props.grips; empty hands filmed from behind (screen_inserts.hands_camera) are held out at their work."""
    held = grips(panel, anchors, poses, lookup)
    who = _subject(panel, poses)
    if part_shot(panel) == 'HANDS' and _is_rear_request(panel) and who in poses and who not in dict(held):
        return *held, (who, EMPTY_HANDS)
    return held


def _parallel_actions(panel: dict, camera: Camera, poses: dict[str, Pose], drawn: frozenset, anchors: dict,
                      room_h: float) -> dict:
    """RoomBlocking actions and prop_actions: (name, parallel_action) for each drawn person who is not the focus,
    and each prop with one (a screen, a vehicle) that is not the focus and is in frame: held by someone drawn, or
    resting at or named after an anchor on the frame. Without it an entity the camera catches has no action."""
    state = panel.get('state') or {}
    focus = _focus_person(panel, poses)
    focus_prop = str(((panel.get('drama_requirements') or {}).get('focus_priority') or {}).get('primary_target') or '')
    w, d = anchors['room_m']
    claims = {c.name: c for c in prop_claims(panel, anchors)}

    def in_frame(prop: str) -> bool:
        claim = claims.get(prop)
        if claim and claim.holder in drawn:
            return True
        resting = (claim.resting_anchor if claim and claim.resting else None) or prop
        item = match_anchor(resting, anchors, strict=True)
        u, v, z = project(camera, (float(item.get('x', 0.5)) * w, float(item.get('y', 0.5)) * d,
                                   float(item.get('z') or 0.0) * room_h)) if item else (-1, -1, -1)
        return z > 0 and 0 <= u <= 1 and 0 <= v <= 1

    people = [(a['name'], act) for a in state.get('actors') or [] if a.get('name') in drawn and a['name'] != focus
              and (act := (a.get('parallel_action') or '').strip())]
    things = [(p['name'], act) for p in state.get('props') or [] if p.get('name') and p['name'] != focus_prop
              and (act := (p.get('parallel_action') or '').strip()) and in_frame(p['name'])]
    return {'actions': tuple(people), 'prop_actions': tuple(things)}


def _pair_side(names: list[str], poses: dict[str, Pose], room_m) -> tuple[tuple, tuple]:
    """Midpoint of the first two people (by name) and the unit normal of their line toward the master side."""
    a, b = sorted(names)[:2]
    (ax, ay), (bx, by) = poses[a].metres(room_m), poses[b].metres(room_m)
    nx, ny = _line_side(a, b, poses, room_m)
    return ((ax + bx) / 2, (ay + by) / 2, 0.0), (nx, ny, 0.0)


_FRAME_TEXT = ('visual_start', 'visual_end')  # the panel's prose the render and QA prompts carry with the block


def _mentioned(panel: dict, names: frozenset) -> frozenset | None:
    """Who of `names` the frame text names outside their own ACTOR lines (which leave the prompt with them,
    `prompt_builder.without_unseen`): their 'do not draw' line answers a mention; for anyone else it is noise
    (Sevens S6P1: ten lines for performers waiting off the sand, named nowhere else). None before Pass 2 wrote the
    frame text: Pass 2 writes an ACTOR line for no one the block marks 'do not draw'."""
    if not any(panel.get(k) for k in _FRAME_TEXT):
        return None
    # a name is written capitalised: 'busy arena spectators', 'cavalry saber' name no Arena-Attendant, Saber-Duelist
    lines = [' '.join(re.findall(r"\b[A-Z][\w'’-]*", line)).lower()
             for line in '\n'.join(str(panel.get(k) or '') for k in _FRAME_TEXT).splitlines()
             if not own_line(names, line)]
    return frozenset(n for n in names if any(names_person(n, line) for line in lines))


def _pov_camera(camera: Camera, pose: Pose, pov: tuple, room_m) -> bool:
    """The camera stands behind the subject, looking toward the point of view."""
    hx, hy = pose.metres(room_m)
    fx, fy = camera.target[0] - camera.position[0], camera.target[1] - camera.position[1]
    return (hx - camera.position[0]) * fx + (hy - camera.position[1]) * fy > 0 and \
        (pov[0][0] - hx) * fx + (pov[0][1] - hy) * fy > 0
