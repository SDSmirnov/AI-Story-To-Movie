"""What a resolved panel contradicts, and the camera anchor that fixes it."""
import functools
import json
import math
import re

from lib.core.utils import ANCHOR, VIEW_CANONICAL, speaker_lines
from lib.studio.geometry.blocking.background_lines import _box, _drawn_objects, lens_clear_m, unseen_anchors
from lib.studio.geometry.blocking.blocking import part_shot, scale_of
from lib.studio.geometry.blocking.camera_rig import _back_to
from lib.studio.geometry.blocking.in_frame import _heads, _shown
from lib.studio.geometry.blocking.lens_clearance import _blocked_by, _hiders, struck
from lib.studio.geometry.blocking.mannequins import _chest, _head
from lib.studio.geometry.blocking.panel_props import _prop_claim_for_target, prop_conflicts
from lib.studio.geometry.blocking.room_model import RoomBlocking, _focus_person, from_text
from lib.studio.geometry.positions.people_names import person_named
from lib.studio.geometry.positions.room_solids import _footprint, gap_m, is_thicket, match_anchor, solid_parts
from lib.studio.geometry.positions.positions import spatial_conflicts
from lib.studio.geometry.render3d.lens_lines import blocks_lens
from lib.studio.geometry.rooms import floor_walk
from lib.studio.geometry.rooms.flights import LEVEL_M, underfoot_m, up_a_level
from lib.studio.geometry.rooms.room_models import is_sloped, walkable_floor_m
from lib.studio.geometry.rooms.room_sketch import build_sketch_spec


@functools.lru_cache(maxsize=64)
def _floor_cells(anchors_key: str) -> tuple[set, float, float] | None:
    """Floor cells a person reaches from inside the entrance door (room_plan's walk check), with the room size."""
    anchors = json.loads(anchors_key)
    spec = build_sketch_spec(anchors, [], {})
    w, d = anchors['room_m']
    door = next((o for o in spec['objects'] if o['category'] == 'door'
                 and floor_walk._on_wall(*o['center_m'][:2], w, d)[0] == 'entrance'), None)
    if not door:
        return None
    obstacles = floor_walk._obstacles(spec)
    return floor_walk._reachable(obstacles, w, d, floor_walk._inside_point(*door['center_m'][:2], w, d)), w, d


def _unreachable(anchors: dict, item: dict) -> bool:
    """No floor cell within reach of the anchor connects to the entrance; one up a level, of a flight's foot."""
    floor = _floor_cells(json.dumps(anchors, sort_keys=True))
    if not floor or not floor[0]:
        return False
    cells, w, d = floor

    def near_floor(obj: dict) -> bool:
        x, y = float(obj.get('x', 0.5)) * w, float(obj.get('y', 0.5)) * d
        hx, hy = (s / 2 for s in _footprint(obj, (w, d)))
        near = floor_walk.REACH_M + floor_walk.BODY_M
        return any(max(0.0, abs((i + 0.5) * floor_walk.CELL_M - x) - hx) ** 2
                   + max(0.0, abs((j + 0.5) * floor_walk.CELL_M - y) - hy) ** 2 <= near ** 2 for i, j in cells)

    x, y = float(item.get('x', 0.5)) * w, float(item.get('y', 0.5)) * d
    if walkable_floor_m(item) is not None or up_a_level(item) or underfoot_m(x, y, anchors, (w, d)) > LEVEL_M:
        return not any(near_floor(o) for o in anchors.get('objects', []) if is_sloped(o))
    return not near_floor(item)


# where a motion goes, not what it peers across or passes (Sniper S2P7, S3P2)
_MOVE_TO = re.compile(rf'\b(?:to|onto|into|reach(?:es|ing)?|cross(?:es|ing)?|down|up|along)\s+(?:the\s+)?{ANCHOR.pattern}')

# a fall from a height needs no stairs (Sniper S2P10)
_FALL = re.compile(r'\b(?:fall|falls|fell|falling|tumbl\w*|plung\w*|topples?|crumples?)\b', re.I)


def move_targets(motion: str) -> list[str]:
    return _MOVE_TO.findall(motion or '')


_CLOSE_SCALES = frozenset({'MCU', 'CU', 'ECU'})
NO_CAMERA = 'but no camera'
UNFRAMED_FOCUS = f'is the focus {NO_CAMERA}'


def _screened(b: RoomBlocking, name: str) -> list[str]:
    """The things of the place across the lines from the lens to both head and chest of someone: the frame shows them
    instead. What the sketch strikes hides nobody, nor does a tree, a trunk under a crown; a thicket does, but whoever is in it."""
    lens, clear = b.camera.position, lens_clear_m(b)
    thickets = {o.get('id') for o in b.anchors.get('objects', []) if is_thicket(o, b.room_m)}
    objects = {o['id']: o for o in _drawn_objects(b.anchors) if o['category'] != 'tree'}
    parts = [p for p in solid_parts(b.anchors, b.room_m, glass=False)
             if p[0] in objects and not blocks_lens(objects[p[0]], lens, b.camera.target, reach=clear)]
    parts += [(i, box[0], box[-1]) for i, o in objects.items() if i in thickets for box in [_box({**o, 'yaw_degrees': 0})]]
    head, chest = (_hiders(lens, at(b.poses[name], b.room_m), parts) for at in (_head, _chest))
    return sorted(head | chest) if head and chest else []


_EYE_M = 0.04  # from the middle of the head


def _over_face(b: RoomBlocking, who: str) -> list[str]:
    """Who the sketch draws over the middle of someone's head or either eye: half a face is a face lost, also to the
    partner of an over-the-shoulder (Unforgiven S4P7)."""
    lens, (x, y, z) = b.camera.position, _head(b.poses[who], b.room_m)
    run = math.hypot(x - lens[0], y - lens[1]) or 1.0
    rx, ry = (y - lens[1]) / run * _EYE_M, (lens[0] - x) / run * _EYE_M
    drawn = {n: p for n, p in b.poses.items() if n not in b.hidden}
    return list(dict.fromkeys(name for side in (0, -1, 1) for name in _blocked_by(
        lens, (x + side * rx, y + side * ry, z), drawn, b.room_m, who, proxy=False)))


def conflicts(panel: dict, b: RoomBlocking, elsewhere: frozenset[str] = frozenset()) -> list[tuple[str, str]]:
    """(person, message) for each intent this camera cannot honour: the focus or a must_show person not frameable,
    the focus covered by another body or a thing of the place, a must_hide person every view shows, a move to an anchor nobody can walk to.
    Pass 1B, which places them and requests the view, retries with these."""
    out = []
    shot = (b.camera, b.note, b.cut_back, b.ots)
    who = _focus_person(panel, b.poses)
    for name in ([who] if who and who not in b.unseen else []) + [
            n for n in (panel.get('state') or {}).get('must_show') or [] if n in b.poses and n != who]:
        if not _shown(shot, b.poses, [name], b.room_m):
            out.append((name, f"{UNFRAMED_FOCUS if name == who else f'is in must_show {NO_CAMERA}'} on "
                              f'{b.location}-{b.suffix} frames them: place them where the view sees them, or name '
                              'another view in camera_position'))
    if who and who not in b.unseen and _shown(shot, b.poses, [who], b.room_m):
        if blockers := _over_face(b, who):
            out.append((who, f"is the focus but {', '.join(blockers)} covers their head from every camera tried: "
                             'move one of them or name another view in camera_position'))
        elif things := _screened(b, who):
            out.append((who, f"is the focus but {', '.join(f'[{i}]' for i in things)} hides them: move them clear of it "
                             'or name another view in camera_position'))
    if who in b.framed and not b.screen and b.scale in _CLOSE_SCALES and _back_to(b.camera, b.poses[who], b.room_m) \
            and any(person_named(head, b.poses) == who for head, _ in
                    speaker_lines(panel.get('dialogue') or (panel.get('dialogue_seed') or '').replace(' / ', '\n'))):
        out.append((who, 'speaks in a close shot of their back: name a view or camera_side that shows their face'))
    out += [(n, 'is in must_hide but every view of the place that frames the shot shows them: place them out of '
                'its sight or behind someone') for n in sorted(b.unseen & set(b.poses))
            if not from_text(panel, b.suffix) and _shown(shot, b.poses, [n], b.room_m) and not _screened(b, n)]
    if VIEW_CANONICAL.get(b.suffix, b.suffix) == 'View-From-Entrance':
        for a in (panel.get('state') or {}).get('actors') or []:
            for anchor in move_targets(a.get('motion_action')):
                if (item := match_anchor(anchor, b.anchors, strict=True)) and _unreachable(b.anchors, item):
                    out.append((a.get('name', ''), f'moves to [{anchor}], which no walkable floor reaches'))
    if level := b.anchors.get('station_level_m'):  # no stairs between the levels are modelled
        for a in (panel.get('state') or {}).get('actors') or []:
            if (pose := b.poses.get(a.get('name'))) is None or _FALL.search(a.get('motion_action') or ''):
                continue  # a fall needs no stairs (Sniper S2P10)
            here = 'ground' if pose.floor_m < -level / 2 else 'station'
            for anchor in move_targets(a.get('motion_action')):
                item = match_anchor(anchor, b.anchors, strict=True)
                if item and (item.get('level') or 'station') != here:
                    out.append((a.get('name', ''), f"moves to [{anchor}] {'on the ground' if here == 'station' else 'up on the station'}"
                                                   f', {level:.0f} m from where they stand, with no stairs between'))
    existing = set(out)
    for found in (*spatial_conflicts(panel, b.anchors, b.resolved), *prop_conflicts(panel, b.anchors, elsewhere)):
        if found not in existing:
            existing.add(found)
            out.append(found)
    return out


_LOOKS = {'High-angle': 1, "Bird's-eye": 1, 'Low-angle': -1, "Worm's-eye": -1}  # the lens over the eyes, or under
_TINY_SHARE = 0.1  # a focus person this small a share of the frame's height is a dot on a phone
_SAME_LENS_M = 0.15
_LYING_M = 1.7  # a lying body reads by its length
_HEAD_OFF, _TINY, _REPEATS = 'has the head off the frame', 'of the frame high', 'repeats panel'
_OFF_FRAME = 'a focus target, is out of frame'
RETAKE = re.compile(f'{_HEAD_OFF}|{_TINY}|{_REPEATS}|{_OFF_FRAME}')  # the camera_notes another camera_position puts right: Pass 1B's to retry
_RUN_MPS = 8.0  # faster than people run
_RUNS = re.compile(r'\b(?:runs?|sprints?|dash(?:es)?|rush(?:es)?|races?|charges?)\b[^.;]*?\b(?:to|into|behind)\s+'
                   rf'(?:the\s+)?{ANCHOR.pattern}', re.I)


def too_far(motion: str | None, start: tuple[float, float] | None, anchors: dict, seconds: float) -> tuple[str, float] | None:
    """(anchor, metres) of a run from `start` that `seconds` are too short for."""
    run = _RUNS.search(motion or '')
    item = match_anchor(run[1], anchors, strict=True) if run and start else None
    if not item or walkable_floor_m(item) is not None:
        return None
    w, d = anchors['room_m']
    far = math.dist(start, (float(item.get('x', 0.5)) * w, float(item.get('y', 0.5)) * d))
    return (run[1], far) if far > _RUN_MPS * seconds else None


def _too_fast(panel: dict, b: RoomBlocking) -> list[str]:
    """Whoever runs, on foot, farther than the clip lasts."""
    seconds = panel.get('duration') or 0
    return [f"{a['name']} runs {run[1]:.0f} m to [{run[0]}] in {seconds} s: lengthen the clip or start mid-run"
            for a in (panel.get('state') or {}).get('actors') or []
            if seconds and (pose := b.poses.get(a.get('name'))) and not (pose.rides or pose.animal)
            and (run := too_far(a.get('motion_action'), pose.metres(b.room_m), b.anchors, seconds))]


def camera_notes(panel: dict, b: RoomBlocking, before: tuple[dict, RoomBlocking] | None = None) -> list[str]:
    """What is odd about a camera the pipeline keeps, logged; only RETAKE is retried: a high or low angle on the wrong side
    of its subject's eyes, a focus person too small to read, a head off the frame, a thing it is about out of frame, anyone else in frame behind a thing of
    the place, the previous panel's (`before`) camera on the same people again."""
    out, camera = [], b.camera
    if (who := _focus_person(panel, b.poses)) in b.framed:
        head = _head(b.poses[who], b.room_m)
        angle = (panel.get('drama_requirements') or {}).get('camera_angle')
        over = camera.position[2] - head[2]
        if angle in _LOOKS and over * _LOOKS[angle] < -_SAME_LENS_M:
            out.append(f"{angle}, but the lens stands {abs(over):.1f} m {'above' if over > 0 else 'below'} {who}'s eyes")
        tall = _LYING_M if b.poses[who].posture == 'lying' else b.poses[who].head_z - b.poses[who].floor_m
        share = tall / 2 / math.dist(camera.position, head) / math.tan(math.radians(camera.vfov) / 2)
        if not _of_a_thing(panel, b) and not _heads(camera, b.poses, [who], b.room_m):
            out.append(f"{who}, its focus, {_HEAD_OFF}")
        if things := struck(camera.position, head, solid_parts(b.anchors, b.room_m)):
            out.append(f"the lens stands in {', '.join(f'[{i}]' for i in sorted(things))}; the sketch strikes it")
        if share < _TINY_SHARE:
            out.append(f'{who}, its focus, is {share:.0%} {_TINY}: stand the camera by them, whoever is far off beyond them')
    out += _headless(panel, b, who) + _unaimed(panel, b)
    out += [f"{n} is behind {', '.join(f'[{i}]' for i in things)}" for n in sorted(b.framed - {who, b.ots} - b.hidden)
            if n in b.poses and (things := _screened(b, n))]
    out += _too_fast(panel, b)
    if before and _same_setup(before[1], b):
        out.append(f"{_REPEATS} {before[0].get('panel_index')}'s camera on the same people: name another side or anchor")
    return out


_AT_M = 1.2  # a thing within reach of someone in frame is theirs, under a close frame's edge


def _unaimed(panel: dict, b: RoomBlocking) -> list[str]:
    """Focus targets that are a thing of the place, or a prop left at one, out of frame and of everyone's reach: a CU of
    a placard its reader still walks to, the lens on where he starts (Sevens.07 S3P2)."""
    focus = (panel.get('drama_requirements') or {}).get('focus_priority') or {}
    things = {o['id']: o for o in b.anchors.get('objects', []) if o.get('id')}
    out = []
    for target in (focus.get('primary_target'), focus.get('secondary_target')) if isinstance(focus, dict) else ():
        claim = _prop_claim_for_target(panel, target, b.anchors)
        spot = things.get(str(target).lower()) or (claim.anchor_item if claim else None)
        if not spot or spot['id'] not in things or claim and (claim.holder or claim.wearer or claim.state == 'moving'):
            continue
        near = any(gap_m(spot, (b.poses[n].x * b.room_m[0], b.poses[n].y * b.room_m[1]), b.room_m) <= _AT_M
                   for n in b.framed & b.poses.keys())
        if not near and unseen_anchors(b, [spot['id']]):
            out.append(f"{target}, {_OFF_FRAME} at [{spot['id']}]: open with its person there, or aim the camera at it")
    return out


def _of_a_thing(panel: dict, b: RoomBlocking) -> bool:
    """A shot of a hand, feet, a screen or a prop, or tighter than a head: a ring's holder needs no face in it. A focus that
    is a person's own name is that person, whatever screen they read or prop shares the name ('Dima', his 'Dima-Phone')."""
    focus = (panel.get('drama_requirements') or {}).get('focus_priority') or {}
    target = str((focus.get('primary_target') if isinstance(focus, dict) else focus) or '')
    return bool({scale_of(panel), b.scale} & {'ECU', 'HANDS'} or part_shot(panel)
                or target not in b.poses and (b.screen or _prop_claim_for_target(panel, target)))


def _headless(panel: dict, b: RoomBlocking, focus: str | None) -> list[str]:
    """Whoever else a WS or MS shows from the neck down: one must_show asks for, or one it never named."""
    if b.scale not in ('WS', 'MS') or _of_a_thing(panel, b):
        return []
    must = (panel.get('state') or {}).get('must_show') or ()
    return [f'{n}, in must_show, {_HEAD_OFF}' if n in must
            else f'{n} is in frame from the neck down: add them to must_show or turn the camera off them'
            for n in sorted(b.framed - {focus, b.ots}) if n in b.poses and b.poses[n].posture != 'lying'
            and not b.poses[n].animal and not _heads(b.camera, b.poses, [n], b.room_m)]


_SETUP_USES = 2  # shots one camera set-up gives the same people in a scene: a reverse comes back once
_SETUP_M = 0.5
_SETUP_DEG = 10


def _same_setup(a: RoomBlocking, b: RoomBlocking) -> bool:
    """The same people from about the same camera."""
    return a.location == b.location and a.framed == b.framed \
        and math.dist(a.camera.position, b.camera.position) < _SETUP_M \
        and math.dist(a.camera.target, b.camera.target) < _SETUP_M and abs(a.camera.hfov - b.camera.hfov) < _SETUP_DEG


def repeated_setups(panels: list[dict], shots: list[RoomBlocking | None]) -> list[tuple[object, str]]:
    """(panel_index, note) of each shot of the same people from a camera a scene has used _SETUP_USES times already,
    whatever was cut in between: on screen they are one picture."""
    out, seen = [], []
    for panel, b in zip(panels, shots):
        if not b or from_text(panel, b.suffix):
            continue
        same = [idx for idx, a in seen if _same_setup(a, b)]
        if len(same) >= _SETUP_USES:
            out.append((panel.get('panel_index'), f"shows the same people from the same camera as panels {', '.join(map(str, same))}: "
                                                  'name another view, side or anchor in camera_position'))
        seen.append((panel.get('panel_index'), b))
    return out


def repeated_mounts(panels: list[dict], cabins: list) -> list[tuple[object, str]]:
    """(panel_index, note) for the shot that takes one seat camera over its share of a ride (prompts.CABIN_STAGING)."""
    out, uses = [], {}
    for panel, b in zip(panels, cabins):
        if b:
            uses.setdefault((b.shot, b.camera), []).append(panel.get('panel_index'))
    most = max(_SETUP_USES, sum(map(len, uses.values())) // 3)
    for (shot, _), used in uses.items():
        if len(used) > most:
            out.append((used[most], f"{_REPEATS}s {', '.join(map(str, used[:most]))}'s camera ({shot}), {len(used)} times in "
                                    'the ride: name another mount in camera_position'))
    return out


_TO_LENS = r'(?:to|towards?|nearest|into)\s+(?:the\s+)?(?:camera|lens)\b'
_SAYS_BACK = re.compile(rf'\bback of (?:\w+ )?(?:head|neck)\b|\bback\b[^,;.]{{0,30}}?\b{_TO_LENS}', re.I)
_SAYS_FACE = re.compile(rf'\bfac(?:e|ing)\s+(?:\w+\s+)?(?:{_TO_LENS}|(?:camera|lens)\b)', re.I)


def side_notes(panel: dict, turns: dict[str, str]) -> list[str]:
    """visual_start showing someone's back where the computed camera sees their face, or the reverse. turns:
    people_lines.frame_facings."""
    out = []
    for line in (panel.get('visual_start') or '').split('\n'):
        who, _, text = line.partition(':')
        turn, back, face = turns.get(who.strip(), ''), _SAYS_BACK.search(text), _SAYS_FACE.search(text)
        if back and not face and 'toward the camera' in turn or face and not back and re.search('back of|from behind', turn):
            out.append(f"visual_start says '{(back or face)[0]}' of {who.strip()}, but this camera sees: {turn}")
    return out


def unseen_notes(panel: dict, b: RoomBlocking) -> list[str]:
    """visual_start drawing someone the computed camera leaves out, not as an over-the-shoulder partner."""
    unseen = set() if from_text(panel, b.suffix) else b.poses.keys() - b.framed - {b.ots}
    lines = {line.partition(':')[0].strip() for line in (panel.get('visual_start') or '').split('\n')}
    return [f'visual_start draws {a["name"]}, whom this camera leaves out: add them to must_show, or take their line out'
            for a in panel['state']['actors'] if a.get('name') in unseen and lines & {a['name'], a.get('visual_ref')}]


_CAMERA_ANCHOR_M = 2.5  # an anchor farther than this from the computed camera is not where it stands

_ABOVE_HEAD_M = 2.1  # an anchor hung with its underside this high is over the camera, never where it stands


def _overhead(item: dict, room_h: float) -> bool:
    """A ceiling anchor, or one hung clear above head height that no wall carries (a projector, a pendant)."""
    z, h = item.get('z'), item.get('height_m')
    return item.get('placement') == 'ceiling' or item.get('placement') != 'wall' and isinstance(z, (int, float)) \
        and float(z) * room_h - (float(h) if isinstance(h, (int, float)) else 0.0) / 2 > _ABOVE_HEAD_M


def _anchor_gaps(b: RoomBlocking) -> dict[str, float]:
    """Anchor id → metres from the computed camera to its footprint; overhead anchors are no camera place (Eagan:
    'cam@ceiling-led-panels', the grid over the whole room nearest every camera)."""
    return {item['id']: gap_m(item, b.camera.position, b.room_m)
            for item in (*b.anchors.get('objects', []), *b.anchors.get('zones', []))
            if item.get('id') and not _overhead(item, b.room_h)}


# text ending in a gaze clause: the anchor after it is looked at ('looking down from X' stands at X)
_GAZED = re.compile(r'\b(?:toward|towards|facing|looking|watching|aimed|past|beyond|background)\b'
                    r'(?:(?!\bfrom\b)[^,;:])*$', re.I)


def repoint_camera(panel: dict, b: RoomBlocking) -> None:
    """camera_position names the anchor nearest the computed camera, in place, where it named one far from it: a
    turned view kept 'near right-wall-steel-column' with the camera at the left wall (WWIMF S2P7), and the anchor
    block put the lens on a column 5.8 m ahead of it. A gaze target stays."""
    if not (gap := _anchor_gaps(b)):
        return
    near = min(gap, key=gap.get)
    text = panel.get('camera_position') or ''
    flat = text.lower().replace(' ', '-')
    ids = {i['id'] for i in (*b.anchors.get('objects', []), *b.anchors.get('zones', [])) if i.get('id')}
    named = sorted((at, -len(i), i) for i in ids if (at := flat.find(i)) >= 0)
    own = next(((at, i) for at, _, i in named if not _GAZED.search(text[:at])), None)
    if own and gap.get(own[1], math.inf) > _CAMERA_ANCHOR_M:  # an overhead anchor is never where it stands
        at, i = own
        panel['camera_position'] = text[:at] + near + text[at + len(i):]
    elif not named and b.turned:
        panel['camera_position'] = f'near {near}'
