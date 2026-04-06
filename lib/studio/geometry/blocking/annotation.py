"""Writes resolved cameras, positions and moves back into the panels."""
import logging
import math
import re

from lib.core.prompts import BELTED_SEATS
from lib.core.utils import ANCHOR, FACELESS, LIPS_AWAY, LIPS_FAR, LIPS_SEEN, off_screen_source, voice_mark
from lib.studio.geometry.blocking.background_lines import off_frame_fixtures, stale_background, unseen_anchors
from lib.studio.geometry.blocking.blocking import concealed_props, equivalent_focal_mm, head_views, pans, scale_of
from lib.studio.geometry.blocking.extra_view import extra_view
from lib.studio.geometry.blocking.panel_checks import _anchor_gaps, camera_notes, conflicts, repeated_mounts, repeated_setups, repoint_camera, side_notes, unseen_notes
from lib.studio.geometry.blocking.people_lines import _framing, frame_facings, frame_sides, world_disposition
from lib.studio.geometry.blocking.place_lines import riders_car
from lib.studio.geometry.blocking.boats import keep_boats
from lib.studio.geometry.blocking.place_lines import seen_boats
from lib.studio.geometry.blocking.resting_spots import _far, _floor_point
from lib.studio.geometry.blocking.room_blocking import _WIDER, panel_blocking
from lib.studio.geometry.blocking.room_model import RoomBlocking, from_text
from lib.studio.geometry.blocking.screen_moves import corner_moves, motion_anchors, screen_directions
from lib.studio.geometry.blocking.street_cars import panel_view, with_street
from lib.studio.geometry.blocking.travel import carried_way, reverses
from lib.studio.geometry.blocking.turn_views import video_extra_turn_refs_enabled, video_turn_refs
from lib.studio.geometry.positions.positions import ground_rings, keep_bodies, keep_sides, panel_place
from lib.studio.geometry.positions.room_solids import match_anchor
from lib.studio.geometry.positions.people_names import person_named, persons_named
from lib.studio.geometry.positions.prop_holders import prop_holder
from lib.studio.continuity.ledger import location_anchors, scene_places, terrain
from lib.studio.geometry.rooms.room_geometry import camera_z_scale_m
from lib.studio.geometry.vehicles import vehicle_geometry, car_body, car_drivers, car_prompt
from lib.studio.geometry.vehicles.seats import SEATS, infer_seat
from lib.studio.screenwriter.cast import person

logger = logging.getLogger(__name__)

_ANGLE_TOKEN = {'Low-angle': 'low-angle', 'High-angle': 'high-angle', 'Dutch-angle': 'dutch-tilt',
                "Bird's-eye": 'overhead', "Worm's-eye": 'low-angle'}
# a header line Pass 2 wrote, placeholder brackets and all ('[MS] [53]mm [low-angle] cam@near exit-door')
_HEADER_LINE = re.compile(r'^(?:\[SCALE\]\s*)?\[?(?:ECU|CU|MCU|MS|MWS|WS|XWS|Macro)\]?\s+\[?\d{1,3}\]?\s*mm\b|cam@', re.I)
# Pass 2's placeholder brackets in that header ('[MS]' -> 'MS'), stripped when no seat camera replaces it
_HEADER_BRACKETS = re.compile(r'[\[\]]')


def camera_header(panel: dict, b: RoomBlocking) -> str:
    """The visual_start/end first line from the computed camera: scale, lens, angle and the anchor it stands at.
    Pass 2 writes no geometry on blocked panels; the video prompt reads its lens from this line."""
    drama = panel.get('drama_requirements') or {}
    scale = {'Macro': 'ECU', 'FEET': 'CU', 'HANDS': 'ECU'}.get(s := drama.get('shot_scale') or b.scale, s)
    gap = _anchor_gaps(b)
    at = f' cam@{min(gap, key=gap.get)}' if gap else ''
    return f"{scale} {equivalent_focal_mm(b.camera)}mm {_ANGLE_TOKEN.get(drama.get('camera_angle'), 'eye-level')}{at}"


# Pass 2's lens in lights_and_camera, and the shot size it opens with; not the gauge of a film stock
_PROSE_LENS = re.compile(r'\b\d{1,3}(?:\.\d+)?(?:\s?[-–]\s?\d{1,3})?\s?mm\b(?!\s*(?:film|stock))', re.I)
_PROSE_SCALE = re.compile(r'^\s*\[?(?:ECU|CU|MCU|MS|MWS|WS|EWS|XWS)\]?(?=[\s,;:])')


def with_lens(text: str, header: str) -> str:
    """lights_and_camera with the header's scale and lens: the video prompt carries both, and two lenses contradict."""
    scale, lens = header.split()[:2]
    return _PROSE_LENS.sub(lens, _PROSE_SCALE.sub(scale, text))


def with_header(text: str, header: str) -> str:
    """The text with its first line the header: Pass 2's own header replaced, else the header prepended."""
    lines = text.strip().splitlines()
    return '\n'.join([header, *(lines[1:] if lines and _HEADER_LINE.search(lines[0]) else lines)])


_SIDE_LINE = re.compile(r'^([\w-]+)(:\s*)(frame-(?:left|right|cent(?:er|re)))\b', re.M)


def with_sides(panel: dict, b: RoomBlocking) -> list[str]:
    """Puts each person's 'Name: frame-left' of visual_start on the side this camera sees them on, and the same word of
    visual_end where the text keeps them on that side and the camera does not pan. Returns what it changed."""
    sides, written, out = frame_sides(b), {}, []
    names = {n: a['name'] for a in panel['state']['actors'] if a.get('name') for n in (a['name'], a.get('visual_ref')) if n}

    def seen(m: re.Match) -> str:
        who = names.get(m[1])
        if who not in sides or who in written and written[who] != m[3]:
            return m[0]
        if who not in written and m[3] != sides[who]:
            out.append(f'visual_start had {who} {m[3]}, this camera sees them {sides[who]}')
        written.setdefault(who, m[3])
        return f'{m[1]}{m[2]}{sides[who]}'

    panel['visual_start'] = _SIDE_LINE.sub(seen, panel.get('visual_start') or '')
    if panel.get('visual_end') and not pans(panel):
        panel['visual_end'] = _SIDE_LINE.sub(lambda m: seen(m) if names.get(m[1]) in written else m[0], panel['visual_end'])
    return out


def _car_shot(panel: dict, scene: dict, lookup, aspect: str, cast: dict | None = None) -> vehicle_geometry.Blocking | None:
    """A car panel follows its seat camera (vehicle_geometry.panel_blocking), as a room panel follows its view:
    - the interior view is the one the camera looks along; only an Interior reference is replaced, an Exterior one is
      Pass 2's choice for a camera outside (interiors became the mirror-back and behind-the-rear-seat views);
    - a seated person the block says not to draw is out of frame, out of `references`, and their ACTOR lines leave
      visual_start/visual_end: an older block drew the over-the-shoulder owner as a 'foreground shoulder' the lens
      never shows, and the render drew him and widened a CU to an MS to fit him (Billionaire-fresh S2P4);
    - given the cast, a rider the panel stows as cargo sits in a free seat (car_drivers.seated_riders) and a driver
      sits at a free wheel of a car that drives (car_drivers.seat_driver);
    - every occupant the block draws is in `references` (a driver at the frame edge too), and the thing an insert is on."""
    if cast is not None:
        if base := car_body.vehicle_base(panel, scene, cast.get):
            car_drivers.seated_riders(panel.get('state', {}).get('actors', []), cast, ' '.join(
                str((scene or {}).get(k) or '') for k in ('initial_disposition', 'scene_instructions')), base)
        car_drivers.seat_driver(panel, scene, cast)
    if not (b := vehicle_geometry.panel_blocking(panel, scene, lookup, aspect)):
        for field in ('visual_start', 'visual_end'):  # no seat camera: Pass 2's header, its placeholder brackets out
            if (lines := (panel.get(field) or '').splitlines()) and _HEADER_LINE.search(lines[0]):
                panel[field] = '\n'.join([_HEADER_BRACKETS.sub('', lines[0]), *lines[1:]])
        return None
    b = with_street(b, panel, scene, lookup)
    refs = panel.get('location_references') or ([b.view] if b.street else [])
    if refs and (refs[0].endswith(car_body.INTERIOR_SUFFIXES) or b.shot.startswith('windshield-')):
        refs = [b.view, *refs[1:]]
    if b.street and refs:  # its PNG is the render's picture of what the windows show
        refs = [refs[0], *(r for r in refs[1:] if not r.startswith(f'{b.street.place}-View-')), b.street.view]
    if refs:
        panel['location_references'] = refs
    seated, hidden, gone = {o.name for o in b.occupants}, set(b.hidden), set()
    belted = {o.name for o in b.occupants if o.seat in BELTED_SEATS}
    tokens, heads = car_prompt.profile_tokens(b), {}
    for actor in panel.get('state', {}).get('actors', []):
        if (key := actor.get('visual_ref') or actor.get('name')) in seated:
            actor['in_frame'] = key not in hidden
            actor['at_edge'] = key in b.edged
            names = {n for n in (actor.get('name'), actor.get('visual_ref')) if n}
            if key in hidden:
                gone |= names
            elif key in tokens:
                heads.update(dict.fromkeys(names, (tokens[key], key in belted)))
            if key not in hidden and actor.get('visual_ref') and (actor.get('implied_driver') or lookup(key)) \
                    and key not in (refs := panel.setdefault('references', [])):
                refs.append(key)  # whoever the block draws: the driver at the frame edge too (Sevens S2P2)
    focus = str((panel.get('drama_requirements') or {}).get('focus_priority') or '')
    aimed = [n for p in panel['state'].get('props') or [] if (n := p.get('name') or '') and n in focus and lookup(n)
             and b.shot.startswith('held-')]
    if gone or aimed:
        panel['references'] = [r for r in dict.fromkeys([*(panel.get('references') or []), *aimed]) if r not in gone]
    for actor in panel.get('state', {}).get('actors', []):
        if (actor.get('visual_ref') or actor.get('name')) in seated:
            _in_cabin(actor)
    if panel.get('dialogue'):
        panel['dialogue'] = _placed_voices(panel['dialogue'], panel['state']['actors'], set(),
                                           cast and (lambda nick: person(nick, cast)))
    header = car_header(panel, b)
    if panel.get('lights_and_camera'):
        panel['lights_and_camera'] = with_lens(panel['lights_and_camera'], header)
    for field in ('visual_start', 'visual_end'):
        if text := panel.get(field):
            text = '\n'.join(_seated_line(line, heads) for line in text.splitlines()
                             if line.split(':', 1)[0].strip() not in gone)
            panel[field] = with_header(_ANCHOR_REF.sub(_unbracket, text), header)
    return b


# A car has no anchors: a place id in a car panel is the street its windows show, where Pass 1B stood the camera and
# seated people (Billionaire S1: 'cam@[right-bus-shelter-30m]', 'rear seat at [station-double-arm-lantern], 1.2m
# toward [behind-end-building-facade]'), beside the VEHICLE BLOCKING's own camera and seats.
_ANCHOR_REF = ANCHOR
_ANCHOR_CLAUSE = re.compile(rf',?\s*(?:(?:about\s+)?[\d.,]+\s*c?m\s+)?(?:at|near|by|beside|behind|toward|towards|'
                            rf'away from|from)\s+{ANCHOR.pattern}(?:\s+from\s+[\w-]+)?', re.I)


def _unbracket(m: re.Match) -> str:
    return m[1].replace('-', ' ')


def _in_cabin(actor: dict) -> None:
    """A seated occupant's text without the street's anchors: the seat says where they are and which way their body
    faces (prompts.CAR_SEATED), a window landmark they look at stays as words."""
    actor.pop('chest_direction', None)
    if actor.get('position'):
        actor['position'] = _ANCHOR_CLAUSE.sub('', actor['position']).strip(' ,')
    for key in ('gaze_target', 'head_direction'):
        if actor.get(key):
            actor[key] = _ANCHOR_REF.sub(_unbracket, actor[key])


def car_header(panel: dict, b) -> str:
    """The visual_start/end first line from the seat camera, as `camera_header` from a room's: Pass 2's own named a
    street anchor and a lens of its choosing (19–172 mm in one car scene), and the video prompt reads its lens."""
    drama = panel.get('drama_requirements') or {}
    scale = {'Macro': 'ECU', 'FEET': 'CU', 'HANDS': 'ECU'}.get(s := drama.get('shot_scale') or b.scale, s)
    return (f"{scale} {equivalent_focal_mm(b.camera)}mm {_ANGLE_TOKEN.get(drama.get('camera_angle'), 'eye-level')} "
            f"cam@{b.shot}")


_PROFILE_TOKEN = re.compile(r'\b(?:FRONTAL|3Q-FRONT|SIDE|3Q-REAR|BACK)(?=\s*→)')
_CHEST = re.compile(r'chest->\[?[^,\]]*\]?')


def _seated_line(line: str, heads: dict[str, tuple[str, bool]]) -> str:
    """An ACTOR line of a seated occupant with the block's PROFILE token and, belted, the chest square to the hood: a
    front seat faces it (prompts.CAR_SEATED); Pass 2 wrote '3Q-REAR, chest->rear-left-seat' for a head the block had
    in profile. A rear passenger's chest stays as written."""
    if (head := heads.get(line.split(':', 1)[0].strip())) is None:
        return line
    line = _PROFILE_TOKEN.sub(head[0], line, count=1)
    return _CHEST.sub('chest->windshield', line, count=1) if head[1] else line


ANNOTATE_PASSES = 4  # a pass writes the widened scale, in_frame and the turned view: inputs of the next pass's blocking


def _shots(scenes: list[dict]) -> list:
    return [(p.get('location_references'), scale_of(p), [a.get('in_frame') for a in p.get('state', {}).get('actors', [])])
            for s in scenes for p in s.get('panels', [])]


def annotate(scenes: list[dict], lookup, aspect: str = '9:16', cast: dict | None = None,
             story: list[dict] | None = None) -> dict:
    """Write resolved actor `pos`, the derived camera and the computed visual_disposition onto anchored panels, in place.

    Camera fields: camera_x/y/z (normalized, corrected when they contradicted the view), camera_look_x/y/z,
    camera_hfov. Returns {'panels', 'placed', 'in_frame', 'camera_fixed': [(scene, panel, turn)],
    'conflicts': [(scene, panel, person, message)], 'notes': [(scene, panel, note)]} (see conflicts(), camera_notes()).

    Passes repeat until views, scales and in_frame stop changing, so the stored view is the one panel_blocking computes
    from the stored panel at render time (an ECU widened to a CU is then turned to the face: Learning S4P11)."""
    for sid, pid, name, anchor in ground_rings(scenes, lookup):
        logger.warning(f"    ⚠️  S{sid} P{pid}: its people are placed only on each other; {name} stands at [{anchor}], "
                       "where they were last")
    keep_bodies(story or scenes, lookup)
    keep_boats(story or scenes, lookup)
    keep_sides(story or scenes, lookup)  # a run on one scene remembers the ones before it
    fixed = []
    for _ in range(ANNOTATE_PASSES):
        before = _shots(scenes)
        stats = _annotate_pass(scenes, lookup, aspect, cast)
        fixed += [f for f in stats['camera_fixed'] if f not in fixed]
        if _shots(scenes) == before:
            break
    else:
        logger.warning(f"    ⚠️  blocking did not settle in {ANNOTATE_PASSES} passes; renders may warn of a stored view")
    return stats | {'camera_fixed': fixed}


def _no_camera(panel: dict, scene: dict, lookup, aspect: str) -> str | None:
    """Why a panel of a place with anchors got no camera, its view's or a car seat's, though people are in its frame:
    it renders without a sketch."""
    state = panel.get('state') or {}
    if not (people := [a['name'] for a in state.get('actors') or [] if a.get('in_frame') and a.get('name')]) \
            or not location_anchors(panel_view(panel, scene, lookup), lookup) \
            or vehicle_geometry.panel_blocking(panel, scene, lookup, aspect):
        return None
    hidden = [n for n in people if n in (state.get('must_hide') or ())]
    return f"no camera, no sketch for {', '.join(people)}" + (f": must_hide has {', '.join(hidden)}" if hidden else '')


def _frame_focus(panel: dict) -> dict | None:
    """The focus person is in frame whatever Pass 1A flagged, unless hidden: Sevens.07 S6P2 focused the Swordsman,
    framed only the Netman, and the MS lens stood over the Swordsman's head; the episode failed (UNFRAMED_FOCUS).
    The actor turned, if any."""
    state = panel.get('state') or {}
    focus = (panel.get('drama_requirements') or {}).get('focus_priority') or {}
    primary = str((focus.get('primary_target') if isinstance(focus, dict) else focus) or '')
    hidden = set(state.get('must_hide') or [])
    actors = {a.get('name'): a for a in state.get('actors') or [] if a.get('name') not in hidden}
    if (who := person_named(primary, actors)) and not actors[who].get('in_frame'):
        actors[who]['in_frame'] = True
        return actors[who]
    return None


def far_block(panel: dict, lookup) -> str:
    """The framed people annotate left without a reference image (far_figures), one line each: render and QA."""
    rows = [f"- {f['name']} — {(lookup(f['ref']) or {}).get('video_visual_desc') or f['ref']} — {f['m']} m from the camera"
            for f in panel.get('far_refs') or []]
    return ('FAR FIGURES (no reference image: too small in this frame to match one; draw each from its line):\n'
            + '\n'.join(rows)) if rows else ''


FAR_REF_SHARE = 0.1  # a framed person this small a share of the frame's height gets a text line, not a ref image


def _on_screen(b: RoomBlocking, name: str) -> tuple[float, float]:
    """(share of the frame's height, metres from the lens) of a posed person."""
    pose = b.poses[name]
    tall = pose.head_z - pose.floor_m
    m = math.dist((*pose.metres(b.room_m), pose.floor_m + tall / 2), b.camera.position)
    return tall / (2 * m * math.tan(math.radians(b.camera.vfov) / 2)), m


def _far_held(b: RoomBlocking, state: dict) -> set[str]:
    """Props only far people hold or wear (Dopusk S8P1: rifles 87 m off took a reference image)."""
    return {p['name'] for p in state.get('props') or [] if p.get('name') and prop_holder(state, p['name'])
            and (who := persons_named(p.get('position') or '', b.poses))
            and all(_on_screen(b, n)[0] < FAR_REF_SHARE for n in who)}


def _nearest_first(b: RoomBlocking, state: dict, refs: list[str]) -> list[str]:
    """refs by their distance from the lens, a held prop at its holder's; what stands nowhere keeps its order, last."""
    at = {n: math.dist(_floor_point(b, a), b.camera.position) for n, a in b.props}
    at |= {p['name']: _on_screen(b, who)[1] for p in state.get('props') or []
           if p.get('name') and (who := prop_holder(state, p['name'])) in b.poses}
    for a in state.get('actors') or []:
        if a.get('name') in b.poses:
            ref, m = a.get('visual_ref') or a['name'], _on_screen(b, a['name'])[1]
            at[ref] = min(m, at.get(ref, m))
    return sorted(refs, key=lambda r: at.get(r, math.inf))


def far_figures(b: RoomBlocking, actors: list[dict], keep: set[str]) -> dict[str, tuple[str, float]]:
    """visual_ref → (name, metres from the lens) of framed people under FAR_REF_SHARE of the frame's height: a face
    of a few pixels matches no reference image, and each costs one of the image API's few (Sevens S6P1: five 50 px
    fighters sent five portrait cards). Not whom the focus names (`keep`), nor a ref a nearer person shares."""
    far, near = {}, set()
    for a in actors:
        if not a.get('in_frame') or (n := a.get('name')) not in b.poses or not (ref := a.get('visual_ref')):
            continue
        share, m = _on_screen(b, n)
        if n in keep or share >= FAR_REF_SHARE:
            near.add(ref)
        else:
            far.setdefault(ref, (n, m))
    return {r: v for r, v in far.items() if r not in near}


_TURNS = re.compile(r'\b(?:turn|swivel|spin|whirl|pivot|swing|wheel)(?:s|es)?\b(?! (?:on|off|over|the page))', re.I)


def lips(b: RoomBlocking, actor: dict, card: dict) -> str:
    """How the panel camera sees this person speak (utils.LIPS_*): '' out of frame, or when the clip turns a face it
    opens away from."""
    pose = b.poses[actor['name']]
    if actor['name'] not in b.framed:
        return ''
    if card.get('faceless'):
        return FACELESS
    _, visible, head_on, head = _framing(b, pose)
    if not (visible and head_on):
        return LIPS_AWAY
    rad = math.radians(pose.facing_deg)
    if pose.face_down or head_views(b.camera, head, (math.sin(rad), -math.cos(rad))) == ('back',):
        return '' if _TURNS.search(actor.get('motion_action') or '') else LIPS_AWAY
    return LIPS_FAR if _on_screen(b, actor['name'])[0] < FAR_REF_SHARE else LIPS_SEEN


def _placed_voices(dialogue: str, actors: list[dict], far: set[str], person=None) -> str:
    """Each line's speaker marked off-screen as the camera has them (`utils.voice_mark`); one too far to see speak keeps
    their label; a 'Voice' from a seat is whoever sits in it. person: a nick's ref name ('Сцилла' → Stsilla,
    cast.person), else the label names the actor."""
    near = {a['name']: a for a in actors if a['name'] not in far}
    seated = {seat: n for n, a in near.items() if (seat := a.get('vehicle_position')) in SEATS}

    def placed(line: str) -> str:
        head, colon, text = line.partition(':')
        nick = re.sub(r'\([^)]*\)', '', head).strip()
        who = (person and person(nick) or person_named(nick, near)) if colon else None
        if nick == 'Voice' and (who := seated.get(infer_seat(off_screen_source(head)))):
            head = head.replace(nick, who, 1)
        return f"{voice_mark(head, bool(near[who].get('in_frame')), near[who].get('lips'))}:{text}" if who in near else line
    return '\n'.join(map(placed, dialogue.split('\n')))


def _camera_fields(b: RoomBlocking) -> dict:
    (x, y, z), (tx, ty, tz), (w, d) = b.camera.position, b.camera.target, b.room_m
    zs = camera_z_scale_m(b.room_h)
    # camera_z: the 3 m ladder, clamped; camera_z_m: the height (Sniper S3P2 read 1.0 as 'on the ceiling')
    return dict(camera_x=round(x / w, 3), camera_y=round(y / d, 3), camera_z=round(min(1.0, z / zs), 3),
                camera_z_m=round(z, 2), camera_look_x=round(tx / w, 3), camera_look_y=round(ty / d, 3),
                camera_look_z=round(min(1.0, tz / zs), 3), camera_look_z_m=round(tz, 2),
                camera_hfov=round(b.camera.hfov, 1))


def _annotate_pass(scenes: list[dict], lookup, aspect: str, cast: dict | None) -> dict:
    stats = {'panels': 0, 'placed': 0, 'in_frame': 0, 'camera_fixed': [], 'conflicts': [], 'notes': []}
    for scene in scenes:
        panels = scene.get('panels', [])
        for panel in panels:
            panel.pop('screen_directions', None)
            panel.pop('extra_location', None)
            panel.pop('motion_anchors', None)
            if not video_extra_turn_refs_enabled(panel):
                panel.pop('video_location_references', None)
                panel.pop('video_location_directions', None)
            ground, medium = terrain(panel_view(panel, scene, lookup), lookup)
            gravity = (panel.get('state') or {}).get('gravity') or 'normal'
            if ground and medium == 'air' and gravity == 'normal':  # a street's: the video prompts' grounded physics stand
                panel.pop('terrain', None)
            else:
                panel['terrain'] = {'ground': ground, 'medium': medium,
                                    **({'gravity': gravity} if gravity != 'normal' else {})}
            for actor in panel.get('state', {}).get('actors', []):
                actor.pop('pos', None)
                if actor.pop('out_of_shot', False):  # flags older annotate runs flipped: the story's own back
                    actor['in_frame'] = True
                if actor.pop('into_shot', False):
                    actor['in_frame'] = False
        elsewhere = frozenset(i['id'] for p in scene_places(scene) if (a := location_anchors(p, lookup))
                              for i in (*a.get('objects', []), *a.get('zones', [])) if i.get('id'))
        authored = [_frame_focus(p) for p in panels]
        shots = []
        for panel in panels:  # each camera stored before the next panel's, which keeps its side of whoever moves (travel)
            shots.append(b := panel_blocking(panel, scene, lookup, aspect))
            panel.pop('camera_look_x', None)
            if b and not from_text(panel, b.suffix):
                panel.update(_camera_fields(b))
        stats['notes'] += [(scene.get('scene_id', scene.get('scene_local_id')), p.get('panel_index'),
                            f"{who} crosses the frame the other way than in the panel before, though still going the same way: "
                            'name a view or a camera anchor on that side of them')
                           for p, b in zip(panels, shots) if b and not from_text(p, b.suffix) for who in sorted(b.framed)
                           if reverses(b.camera, carried_way(p, scene, who, b.poses[who], b.anchors))]
        stats['notes'] += [(scene.get('scene_id', scene.get('scene_local_id')), p.get('panel_index'), note)
                           for (p, b), prev in zip(zip(panels, shots), [None, *zip(panels, shots)])
                           if b and not from_text(p, b.suffix) for note in camera_notes(p, b, prev if prev and prev[1] else None)]
        stats['notes'] += [(scene.get('scene_id', scene.get('scene_local_id')), *found) for found in repeated_setups(panels, shots)]
        cabins = [None] * len(panels)
        for i, (panel, b, after, nxt, actor) in enumerate(zip(panels, shots, [*panels[1:], None], [*shots[1:], None], authored)):
            if not b:
                if actor:  # no blocking frames them: the story's flag stands
                    actor['in_frame'] = False
                cabins[i] = _car_shot(panel, scene, lookup, aspect, cast)
                if why := _no_camera(panel, scene, lookup, aspect):
                    stats['notes'].append((scene.get('scene_id', scene.get('scene_local_id')), panel.get('panel_index'), why))
                continue
            state = panel['state']
            # the authored flags become the intent once, so in_frame can be derived and a re-run frames the same
            state.setdefault('must_show', sorted(a['name'] for a in state['actors'] if a.get('in_frame') and a.get('name')))
            stats['panels'] += 1
            refs = panel.get('location_references') or [panel_place(panel, scene)]
            if b.scale in _WIDER.values() and b.scale != scale_of(panel):  # widened to frame must_show
                stats['camera_fixed'].append((scene.get('scene_id'), panel.get('panel_index'),
                                              f'{scale_of(panel)} → {b.scale}: frames {", ".join(sorted(b.framed))}'))
                panel['scale'] = b.scale
                if isinstance(panel.get('drama_requirements'), dict):
                    panel['drama_requirements']['shot_scale'] = b.scale
            if b.turned:  # a close shot turned to the subject's face, or a shot turned to whoever it frames
                stats['camera_fixed'].append((scene.get('scene_id'), panel.get('panel_index'),
                                              f'{b.location}-{b.asked} {b.turned} → {b.suffix}'))
            if refs[0] != (view := f'{b.location}-{b.suffix}'):  # the requested or turned view is code's
                panel['location_references'] = [view, *refs[1:]]
                if (comp := panel.get('composite')) and comp['kind'] == 'optical' and comp['inner_ref'] == refs[0]:
                    comp['inner_ref'] = view  # optics on the panel's own view turn with it
            w, d = b.room_m
            actors = state['actors']
            # behind a closed door or gone; a crowd or someone 'beyond [the pool]', with no pose either, keeps the flag
            absent = {a.get('name') for a, why, _ in b.resolved[1]['excluded'] if why in ('shut out', 'departed')}
            for actor in actors:
                if actor.get('name') in b.poses.keys() | absent:
                    actor['in_frame'] = actor['name'] in b.framed
            shown = {n for n, _ in b.prop_actions}
            for prop in state.get('props') or []:
                if prop.get('parallel_action'):
                    prop['in_frame'] = prop.get('name') in shown  # the video prompt's BACKGROUND MOTION reads it
            panel['visual_disposition'] = world_disposition(b, actors)
            if (car := riders_car(b)) and lookup(car[0]) \
                    and car[0] not in (named := panel.setdefault('references', [])):  # its picture goes to the render
                named.append(car[0])
            panel.pop('boats', None)
            if afloat := seen_boats(b):
                panel['boats'] = {name: told for name, (_, told) in afloat.items()}  # the video prompt holds them so
                for name in afloat:
                    if (ref := next((r for r in (name, f'{name}-Exterior') if lookup(r)), None)) \
                            and ref not in (named := panel.setdefault('references', [])):
                        named.append(ref)
            state['anchor_refs'] = sorted({*(p.anchor for p in b.poses.values() if p.anchor), *(a for _, a in b.props),
                                           *(i for i in ANCHOR.findall(state.get('complete_disposition') or '')
                                             if match_anchor(i, b.anchors, strict=True))})
            state['unseen_anchors'] = unseen_anchors(b, state['anchor_refs'])  # the video prompt does not lock them
            if off := off_frame_fixtures(panel, b):  # the video prompt keeps them out (prompt_builder)
                state['off_frame_anchors'] = off
            else:
                state.pop('off_frame_anchors', None)
            turns = {} if from_text(panel, b.suffix) else frame_facings(panel, b)
            stats['notes'] += [(scene.get('scene_id', scene.get('scene_local_id')), panel.get('panel_index'), note)
                               for note in side_notes(panel, turns) + unseen_notes(panel, b)]
            for actor in actors:
                actor.pop('frame_facing', None)
                actor.pop('lips', None)
                if actor.get('name') in b.poses and (seen := lips(b, actor, lookup(actor.get('visual_ref') or actor['name']) or {})):
                    actor['lips'] = seen
                if turn := turns.get(actor.get('name')):
                    actor['frame_facing'] = turn  # spells Pass 2's PROFILE token in render prompts
                stats['in_frame'] += bool(actor.get('in_frame'))
                if pose := b.poses.get(actor.get('name')):
                    actor['pos'] = pose.as_dict(b.room_m)
                    stats['placed'] += bool(actor.get('in_frame'))
            if from_text(panel, b.suffix):
                continue  # rendered from the text camera, so the eye-level view camera must not overwrite it
            stats['conflicts'] += [(scene.get('scene_id', scene.get('scene_local_id')), panel.get('panel_index'), *c)
                                   for c in conflicts(panel, b, elsewhere)]
            panel['motion_anchors'] = motion_anchors(panel, b)
            if nxt and (nxt.location != b.location or (after.get('state') or {}).get('time_cut')):
                nxt = None  # another place's metres, or moved in the time cut: no walk of this clip
            if lines := corner_moves(panels, shots, i, scene) + screen_directions(panel, b, nxt):
                panel['screen_directions'] = lines
            if video_extra_turn_refs_enabled(panel):
                extra_slugs, extra_dirs = video_turn_refs(panel, b, nxt, lookup)
                if extra_slugs:
                    panel['video_location_references'] = extra_slugs
                    panel['video_location_directions'] = extra_dirs
                else:
                    panel.pop('video_location_references', None)
                    panel.pop('video_location_directions', None)
            if extra := extra_view(panel, b, lookup):
                panel['extra_location'] = extra
            repoint_camera(panel, b)
            header = camera_header(panel, b)
            if panel.get('lights_and_camera'):
                panel['lights_and_camera'] = with_lens(panel['lights_and_camera'], header)
            for field in ('visual_start', 'visual_end'):
                if panel.get(field):
                    panel[field] = stale_background(with_header(panel[field], header), b)
            if panel.get('visual_start'):
                stats['camera_fixed'] += [(scene.get('scene_id'), panel.get('panel_index'), note) for note in with_sides(panel, b)]
            # refs follow the framing: the image model drew a framed-out actor whose ref it was given (WWIMF S2P9)
            framed = [v for a in actors if a.get('in_frame') and (v := a.get('visual_ref')) and lookup(v)]
            # what the shot is about stays referenced: a creature or object no state lists (CRAB S4P3/P6: the crab
            # the point of view looks at never reached the image model)
            focus = (panel.get('drama_requirements') or {}).get('focus_priority') or {}
            targets = [t for t in ((focus.get('primary_target'), focus.get('secondary_target'))
                                   if isinstance(focus, dict) else ()) if isinstance(t, str)]
            people = {a.get('name') for a in actors}
            far = far_figures(b, actors, {n for t in targets for n in persons_named(t, people)})
            dropped = {*b.low_props, *concealed_props(panel), *far,
                       *(({n for n, a in b.props if _far(b, a)} | _far_held(b, state)) - set(targets)),
                       *(v for a in actors if a.get('name') in b.poses.keys() | absent and not a.get('in_frame')
                         and (v := a.get('visual_ref')) not in framed)}
            aimed = [t for t in targets if t not in people and lookup(t)
                     and t not in (panel.get('state') or {}).get('must_hide', ())]
            panel['references'] = _nearest_first(b, state, [
                r for r in dict.fromkeys([*(panel.get('references') or []), *framed, *aimed]) if r not in dropped])
            if panel.get('dialogue'):
                panel['dialogue'] = _placed_voices(panel['dialogue'], [a for a in actors if a.get('name') in b.poses],
                                                   {n for n, _ in far.values()}, cast and (lambda nick: person(nick, cast)))
            if far:
                panel['far_refs'] = [{'name': n, 'ref': r, 'm': round(m)} for r, (n, m) in far.items()]
            else:
                panel.pop('far_refs', None)
        stats['notes'] += [(scene.get('scene_id', scene.get('scene_local_id')), *found) for found in repeated_mounts(panels, cabins)]
    return stats
