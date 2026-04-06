"""Deterministic checks of Pass 2 / Pass 3 output against rules the prompts mark as HARD FAILURE."""
import math
import os
import re
from collections.abc import Callable, Iterator
from itertools import pairwise

from lib.core.prompts import (AGENTS, BELTED_SEATS, CAR_SEATED, CLIP_MIN_SECONDS, IMPACT_HOLD_SECONDS, LINE_PAUSE, MANY_MOVES, MOVE_SECONDS, MOVES, POSTURES,
                              REMOTE_PARTY, SCALE_RUN, VOICE_CHARS_PER_SEC, video_max_seconds)
from lib.animation.prompt_builder import acts_in, clean_motion, in_end_frame, unlisted
from lib.core import style_limits
from lib.core.utils import ANCHOR, ANCHOR_ID_BODY, BRACKETED, cyrillic, delivery, off_screen_source, speaker_lines, speech_schedule
from lib.studio.continuity import ledger
from lib.studio.geometry.blocking.blocking import insert_prop, movement, part_shot
from lib.studio.geometry.blocking.boats import adrift, sail
from lib.studio.geometry.positions import seating
from lib.studio.continuity.ledger import Issue, area_of, environment_kind, location_anchors, scene_places
from lib.studio.geometry.positions.people_names import names_person
from lib.studio.geometry.positions.prop_holders import prop_holder
from lib.studio.geometry.positions.room_solids import match_anchor
from lib.studio.geometry.positions.spatial_claims import stated_posture
from lib.studio.geometry.vehicles.seats import is_boat
from lib.studio.qa.plan_lint import (
    _ACTION,
    _PARTS, _SEED, _SENTENCE, _lines, _seeds, panel_blocks, sentences, _stems as _plan_stems, invented_vo, restated_vo,
)

# the styles' hard caps (pass1_architecture.md) and the schema's duration description: a 7 s cold open, a 13 s
# verbal hook and an 8 s pivot (Doppelganger S1) held a monologue the clip could not
HOOK_MAX_SECONDS = {'cold_open': 4, 'verbal_hook': 4, 'pivot': 4}

# a single tear is allowed (motion_dynamics.md)
_FLUIDS = re.compile(
    r"\b(?:tears\s+(?:well|stream|roll|run|fill|glint|brim|spill|pool|stand)\w*|tear[- ](?:tracks?|streaked|film)|teary"
    r"|eyes\s+(?:brim|glisten|well|moisten)\w*|(?:wet|glistening|glassy)\s+(?:film|sheen)"
    r"|glisten\w*\s+(?:eyes|cheeks?|skin|lashes|with\s+moisture)|(?:eye)?lash(?:es)?\s+glisten\w*"
    r"|moisture\s+(?:pool|glint|stand)\w*|wet\s+(?:lower\s+|upper\s+)?(?:eye)?lash\w*"
    r"|sweat(?:s|ing|y|ed|-soaked|-slick)?|saliva|drool\w*|spittle"
    r"|visible\s+(?:breath|exhale)|breath\s+(?:cloud|vapou?r|dissipates)|(?:wisp|fog)\s+of\s+breath"
    r"|(?:vapou?r|steam|condensation)\s+from\s+(?:his|her|their|the)?\s*(?:nose|mouth|lips))\b", re.I)
_TO_CAMERA = re.compile(r"\b(?:toward|towards|away\s+from)\s+(?:the\s+)?(?:camera|lens|viewer)\b", re.I)
_DESTINATION = re.compile(rf'\b(?:to|toward|towards|into|onto)\s+(?:the\s+)?{ANCHOR.pattern}')
_POSTURE = re.compile(r'\b(?:sits?|sitting|sat|kneel\w*|knelt|crouch\w*|(?:lies?|lay)\s+down|stands?\s+up'
                      r'|(?:rises?|gets?\s+up)\s+(?:from|off|to)\b)', re.I)
_POSTURE_DONE = re.compile(rf'{_POSTURE.pattern}|\b(?:seated|kneeling|crouching|lowers?\s+(?:him|her|them)sel\w+'
                           r'|sinks?\s+(?:down|onto|into))\b', re.I)
# below an ECU's frame: the video model pulls back to show them
_BELOW_CHIN = re.compile(r'\b(?:shoulders?|arms?|hands?|fingers?|knuckles?|wrists?|elbows?|chest|ribcage|ribs|torso'
                         r'|waist|hips?|legs?|knees?|feet|foot|weight\s+(?:shifts?|transfers?))\b', re.I)
_FACE = re.compile(r'\b(?:face|eyes?|gaze|lips|mouth|brows?|forehead|jaw|cheeks?|tears?|expression|pupils?|eyelids?'
                   r'|lashes|stare)\b', re.I)
_CHEST_TOKEN = re.compile(r'chest->\[?[^,\]\s]*\]?', re.I)  # ACTOR line orientation, not a body in frame
# 'lips part 3 mm' (Lincor S1, every panel): the video model renders no millimetre; a lens, film or calibre is no move
_MILLIMETRES = re.compile(r'\b\d+(?:[.,]\d+)?\s?mm\b(?!\s*(?:lens|prime|focal|equivalent|film|pistol|handgun|gun|rifle'
                          r'|round|bullet|shell|cartridge|calib(?:er|re)))', re.I)
# a parallel_action holds its place ('stands braced' is no move)...
_MOVE = re.compile(r'\b(?:(?:sit|sits|sat|stand|stands|stood|kneel|kneels|knelt|crouch|crouches|lie|lies|lay)\s+(?:up|down)'
                   r'|rises|rose|gets\s+up|(?<!sweat )(?<!blood )(?<!tears )(?<!water )(?:walk|step|stride|cross|run|approach|enter|exit|leave|go)(?:s|es|ing)?)\b(?!-)',
                   re.I)
# ...but is never still: the video model invents a move for a still figure (PASSIVE MOTION LAW)
_STILL = re.compile(r'\b(?:motionless|stock-still|(?:stands?|stood|sits?|sat|stays?|holds?|remains?)\s+(?:\w+\s+)?still|frozen|unmoving'
                    r'|immobile|statues?)\b'
                    r'|^\s*(?:watch|listen|look|stare|gaz)\w*\b(?!.*(?:,|\band\b|\bwhile\b))', re.I)
# what a close shot cannot show: the video model pulls back or cuts to show it (Doppelganger S1: P6 cut to a palm on
# the tablet 'below lower frame-edge', P9 pulled back to rubbing palms) — entering from below is fine
_BELOW_FRAME = re.compile(r'(?<!from )\b(?:below|beneath|under)\s+(?:the\s+)?(?:lower\s+|bottom\s+)?(?:frame(?:[- ]edge)?|crop'
                          r'|collarbone\s+crop)\b|(?<!upper-)(?<!upper )\b(?:chest|waist|lap|table|tabletop|desk)[- ](?:level'
                          r'|height)\b', re.I)
# an ECU leaning the face or body: the frame must follow it (S1P7 'face leans 15 cm toward Manager' pulled back)
_ECU_LEAN = re.compile(r'\b(?:torso|body|face|chest|shoulders?)\s+lean\w*|\blean\w*\s+(?:forward|toward|towards|over|across'
                       r'|into|closer)\b|\b\d+\s?cm\s+lean\b', re.I)
# a close shot's camera travelling or turning: an I2V model invents the space it reveals (S1P3 Truck crossed the
# line, S1P5 Pan orbited the table); a dolly keeps the subject, a handheld stays in place
_CLOSE_MOVES = frozenset({'Truck', 'Pan', 'Tilt', 'Pedestal'})
# a seated car occupant's body twisting toward the rear (CAR_SEATED): 'torso turned toward backseat', 'torso rotates
# 30 degrees further', 'right elbow hooked on seatback', 'arm draped over passenger seatback'
_TWIST = re.compile(r'\b(?:torso|body|chest|hips?|trunk|upper\s+body)\s+(?:\S+\s+){0,3}?(?:turn|rotat|twist|swivel|pivot'
                    r'|angl)\w*|\b(?:turn|twist|swivel)\w*\s+(?:round|around)\b'
                    r'|\b(?:sits?|sitting|seated)\s+(?:sideways|rotated|turned|twisted|angled|swiveled)\b'
                    r'|\b(?:arms?|elbows?|forearms?)\s+(?:\S+\s+){0,2}?(?:draped|hooked|slung|thrown|propped|resting|rests|'
                    r'braced)\s+(?:over|across|on|along)\s+(?:\S+\s+){0,2}?(?:seat\s?-?backs?|backrests?|headrests?)\b', re.I)
_NOT_SEATS = frozenset({'none', 'outside', 'cargo', 'trunk', ''})
_OUT_OF_FRAME = re.compile(r'\b(?:below|beyond|outside|out of|off)[ -](?:the\s+)?(?:\w+\s+)?frame\b', re.I)
# 6-letter stems absorb inflection; 5 matched 'отвратителен' to 'отвращением'
_SOURCE_SHARE, _STEM = 0.75, 6
# a call device held to the ear, or talking into or over it
_ON_CALL = re.compile(r'\b(?:handset|receiver|(?:tele)?phone|radio|walkie[- ]talkie|intercom)\b[^.;|]{0,40}?\b(?:to|at|'
                      r'against)\s+(?:his|her|their|the)\s+ear\b|\b(?:on|into|over)\s+the\s+(?:tele)?(?:phone|line|radio|'
                      r'intercom|handset|receiver)\b', re.I)


# camera geometry Pass 2 leaves to the BLOCKING block on blocked panels. Millimetres are a lens only beside a lens word
# or after a shot size ('MCU 50mm'): 'lips part 2 mm' (a micro-motion, Doppelganger S3P4) failed Pass 2 as a lens
_LENS_MM = r'\d+(?:[.,]\d+)?\s?mm\b'
_GEOMETRY = re.compile(r'\bframe[- ](?:left|right|cent(?:er|re))\b|\b\d+(?:[.,]\d+)?\s?m from (?:the )?(?:lens|camera)\b'
                       rf'|\bcam@|\b{_LENS_MM}(?=[\s-]*(?:lens|prime|focal|fisheye|telephoto|wide[- ]angle|anamorphic))'
                       rf'|\b(?:ECU|CU|MCU|MS|MLS|MWS|WS|LS|EWS|close-up|medium shot|wide shot)\]?\s+\[?{_LENS_MM}', re.I)


# a stand-in the model meant to replace, a whole line of it or a marker ('Distracting placeholder to be replaced below.');
# a prop may be a placeholder ('a placeholder card on the table')
_STAND_IN = re.compile(r'^[^\n:]*\bplaceholder\b[^\n:]*\b(?:replaced?|below|above|later)\b[^\n]*$|\bto be (?:replaced|filled in|determined)\b'
                       r'|\blorem ipsum\b|\b(?:TODO|TBD|FIXME)\b', re.M)


def _stems(text: str) -> list[str]:
    return [w[:_STEM] for w in re.findall(r'\w+', text.lower().replace('ё', 'е')) if len(w) >= 3]


def invented_lines(dialogue: str, source: str) -> list[str]:
    """Dialogue lines (speaker tags dropped) whose word stems are mostly missing from the source. A line in another
    script than the source is a translation (TARGET_LANGUAGE): its stems cannot match, so it is not compared."""
    known, script = set(_stems(source)), cyrillic(source)
    return [line for _, line in speaker_lines(dialogue) if (stems := _stems(line)) and cyrillic(line) == script
            and sum(s in known for s in stems) / len(stems) < _SOURCE_SHARE]


def _found(pattern: re.Pattern, text: str) -> list[str]:
    return sorted({m.group(0).lower() for m in pattern.finditer(text or '')})


def _by_index(p1a: dict | None) -> dict:
    return {p.get('panel_index'): p for p in (p1a or {}).get('panels', [])}


def _actor_line(name: str, text: str) -> str:
    return m[0] if (m := re.search(rf'^{re.escape(name)}(?:-[\w-]+)?\s*:.*', text, re.M)) else ''  # 'Evelin-Exposed-Corset:' too


def _setup(panel: dict) -> tuple:
    dr = panel.get('drama_requirements') or {}
    return dr.get('shot_scale'), dr.get('camera_angle'), (dr.get('focus_priority') or {}).get('primary_target')


def seated(p1a: dict | None, seats=None) -> dict[int, set[str]]:
    """{panel: names (and visual_refs) Pass 1A seats in a vehicle}, or in one of `seats` (BELTED_SEATS: those
    CAR_SEATED keeps square)."""
    def on(a: dict) -> bool:
        seat = str(a.get('vehicle_position') or '').strip().lower()
        return seat in seats if seats else seat not in _NOT_SEATS

    return {i: {n for a in (p.get('state') or {}).get('actors', []) if on(a)
                for n in (a.get('name'), a.get('visual_ref')) if n}
            for i, p in _by_index(p1a).items()}


def twist_issues(text: str, names: set[str], scene_id, idx, where: str) -> list[Issue]:
    """A seated car occupant's body turned toward the rear in their clauses of `text` (CAR_SEATED): a clause is the
    first named person's ('Ruslan: …, gaze:Alisa' and '… torso rotates. CONCURRENT: Alisa …' are Ruslan's)."""
    owned = {}
    for clause in re.split(r'\n|(?<=\.)\s+|CONCURRENT:|\bwhile\b', text):
        if hits := [(clause.find(n), n) for n in names if n in clause]:
            owned.setdefault(min(hits)[1], []).append(clause)
    issues = []
    for name in sorted(owned):
        if words := sorted({w for line in owned[name] for w in _found(_TWIST, line)}):
            issues.append(Issue(scene_id, idx, name, f"{where} twists {name}'s body {words} in a car seat: "
                                                     f"{CAR_SEATED}"))
    return issues


# A prop that moves itself: CRAB S01E01 S3 'crawls out of the churning foam', 'advances 2 meters forward while dual
# optical lenses turn'. The verb opens one of the prop's own clauses ('as he climbs', 'during his sprint' are a
# carrier's). Not rise, run or fly: smoke rises, water runs, a thrown knife flies.
_SELF_MOVES = re.compile(
    r"(?:^|[,;]\s*|\b(?:and|then|while|it|they|units?)\s+)(?:\w+ly\s+)?((?:crawl|walk|march|advanc|clamber|climb|"
    r"scuttl|creep|crept|emerg|strid|strode|stalk|patrol|hunt|swim|swam|sprint|lunge|leap|prowl|slither)\w*)"
    r"|(?<!\bhis )(?<!\bher )(?<!\btheir )\b((?:lens|lenses|optics|sensors?|eyes?)\s+(?:\w+\s+)?"
    r"(?:turn|swivel|track|lock|scan)\w*)", re.I)
_MOVED = re.compile(r"\b(?:carri(?:ed|es)|carry(?:ing)?|held|holds?|holding|drag(?:s|ged|ging)?|push(?:es|ed|ing)?|"
                    r"pull(?:s|ed|ing)?|tow(?:s|ed|ing)?|thrown|throws?|driven|drives?|driving|kick(?:s|ed)?|slung|"
                    r"clutch(?:es|ed|ing)?|gripp(?:ed|ing)|worn|wearing|fastened|in \S+ hands?)\b"
                    r"|\b\S+'s (?:\w+ ){0,2}(?:hands?|wrist|arm|face|chest|shoulder|belt|neck|pocket|head|back|lap|grip)\b",
                    re.I)


def agent_prop_issues(p1a: dict | None, scene_id, vehicle: Callable[[str], bool] = lambda _: False) -> list[Issue]:
    """Pass 1A: a prop that moves by itself (AGENTS) is an actor, once per prop at its first such panel. Props: a
    vehicle or a place (`vehicle`: a train carriage rolls on), a thing on or moved by someone, a passive form
    ('advanced until its edge touches')."""
    seen, issues = set(), []
    for p in (p1a or {}).get('panels', []):
        for prop in (p.get('state') or {}).get('props') or []:
            name, fields = prop.get('name', ''), (prop.get('position') or '', prop.get('prop_change') or '')
            verb = next((v for f in fields if (v := _SELF_MOVES.search(f.strip())) and not (v[1] or '').endswith('ed')),
                        None)
            if name not in seen and not vehicle(name) and verb and not any(map(_MOVED.search, fields)):
                seen.add(name)
                issues.append(Issue(scene_id, p.get('panel_index'), name, f"{name} moves by itself "
                                    f"({(verb[1] or verb[2])!r}) but is "
                                    f"listed in props: make it an actor in state.actors in every panel it is in. {AGENTS}"))
    return issues


def gang_issues(p1a: dict | None, scene_id, split: Callable[[str], list[str]]) -> list[Issue]:
    """Pass 1A: a whole gang as one actor, once per gang; `split`: the members a name stands for (cast.split_gang)."""
    seen, issues = set(), []
    for p in (p1a or {}).get('panels', []):
        for a in (p.get('state') or {}).get('actors') or []:
            if (name := a.get('name') or '') not in seen and (members := split(name)):
                seen.add(name)
                issues.append(Issue(scene_id, p.get('panel_index'), name, f"{name} is a group, not an actor: in every panel "
                                    f"list each member who is there as an actor of their own: {', '.join(members)}"))
    return issues


def state_issues(p1a: dict | None, scene_id) -> list[Issue]:
    """Pass 1A: a parallel_action that moves or changes posture where neither its own nor the panel's motion_action
    (naming it) moves that entity, or an actor's that is still or only looks; a seated car occupant's pose or motion twisting their body (CAR_SEATED);
    someone beside or touching another with no side, or with the far hand (NEAR_SIDE, `seating.hand_issues`); a pose
    already lying where they fall (`fall_issues`), or on their feet after the fall (`landed_issues`); an end_posture its
    motion_action does not bring about, or the next panel's pose leaves (`ended_issues`)."""
    panels = (p1a or {}).get('panels', [])
    issues = down_issues(panels, scene_id, lambda a: stated_posture(a.get('pose') or ''))
    for p in panels:
        state, action = p.get('state') or {}, p.get('motion_action') or ''
        issues += [Issue(scene_id, p.get('panel_index'), name, message)
                   for name, message in seating.hand_issues(state.get('actors') or [])]
        for a in state.get('actors') or []:
            start, end, did = stated_posture(a.get('pose') or ''), a.get('end_posture'), a.get('motion_action') or ''
            if start != end and {start, end} <= _SETTLED and not (_SITS if end == 'seated' else _SHIFTS).search(did):
                issues.append(Issue(scene_id, p.get('panel_index'), a.get('name') or '', f"opens {start} with end_posture {end}, "
                                    f"but its motion_action never gets them there: write that move, or end_posture {start}"))
            if str(a.get('vehicle_position') or '').strip().lower() in BELTED_SEATS and (name := a.get('name')):
                pose = f"{name}: {a.get('pose') or ''}. {name}: {a.get('motion_action') or ''}"
                issues += twist_issues(pose, {name}, scene_id, p.get('panel_index'), 'pose')
        for e in (state.get('actors') or []) + (state.get('props') or []):
            name = e.get('name') or ''
            if (verbs := _found(_MOVE, e.get('parallel_action') or '')) and not (
                    _MOVE.search(e.get('motion_action') or '') or name and name in action and _MOVE.search(action)):
                issues.append(Issue(scene_id, p.get('panel_index'), name, f"parallel_action moves {verbs}: it stays "
                                    "in place; put the move in motion_action or drop it"))
        issues += [Issue(scene_id, p.get('panel_index'), a.get('name') or '', f"parallel_action {words} is still: the "
                         "video model invents a move for a still figure; give one small action in place (grip "
                         "tightens, weight shifts, head turns)")
                   for a in state.get('actors') or [] if (words := _found(_STILL, a.get('parallel_action') or ''))]
    return issues


def place_issues(p1a: dict | None, scene: dict, scene_id) -> list[Issue]:
    """Pass 1A in a scene of several places: each panel's place is one of them; in an area or a cross-cut nobody
    changes place, so a cross-cut's groups share no one."""
    places = scene_places(scene)
    if len(places) < 2:
        return []
    own, where, issues = {area_of(p).lower(): p for p in places}, {}, []
    for p in (p1a or {}).get('panels', []):
        place = own.get(area_of((p.get('state') or {}).get('place') or '').lower())
        if not place:
            issues.append(Issue(scene_id, p.get('panel_index'), '', f"place {(p.get('state') or {}).get('place')!r} "
                                f"is none of the scene's places: {', '.join(places)}"))
            continue
        for a in (p.get('state') or {}).get('actors') or []:
            where.setdefault(a.get('name') or '', {}).setdefault(place, p.get('panel_index'))
    if (kind := environment_kind(scene)) in ('area', 'crosscut'):
        issues += [Issue(scene_id, min(seen.values()), name, f"is in {', '.join(seen)} (panels "
                         f"{', '.join(map(str, seen.values()))}): in {'an area' if kind == 'area' else 'a cross-cut'} "
                         "each person stays in one place; list a panel's actors only where they are")
                   for name, seen in where.items() if name and len(seen) > 1]
    return issues


CROSS_M = 2.0  # a walk longer than this leaves a close shot


def crossing_issues(p1a: dict | None, p1: dict | None, scene: dict, scene_id, lookup) -> list[Issue]:
    """Pass 1A: the focus of a close shot with a spoken line, whom the next panel has over CROSS_M away, walks out of
    the frame mid-line (Sevens.07 S6P8)."""
    shots, issues = _by_index(p1), []
    panels = sorted((p1a or {}).get('panels', []), key=lambda p: p.get('panel_index', 0))
    for cur, nxt in zip(panels, panels[1:]):
        shot = shots.get(cur.get('panel_index')) or {}
        scale, _, who = _setup(shot)
        if scale not in _CLOSE or (nxt.get('state') or {}).get('time_cut') \
                or not any(head and not _UNSPOKEN.search(head) for head, _ in speaker_lines(shot.get('dialogue_seed') or '')):
            continue
        here, there = (ledger.places(p, scene).get(who) for p in (cur, nxt))
        if not here or not there or here.area != there.area or not (anchors := location_anchors(here.area, lookup)):
            continue
        spots = [match_anchor(p.anchor or '', anchors, strict=True) for p in (here, there)]
        if all(spots) and (far := math.dist(*([s.get('x', 0.5) * anchors['room_m'][0], s.get('y', 0.5) * anchors['room_m'][1]]
                                              for s in spots))) > CROSS_M:
            issues.append(Issue(scene_id, cur.get('panel_index'), who,
                                f'a line is spoken in their {scale}, and the next panel has them {far:.1f} m away, [{here.anchor}] → '
                                f'[{there.anchor}]: the walk leaves the frame mid-line. Keep them at [{here.anchor}] in '
                                'the next panel, or have a panel with no line perform the walk'))
    return issues


def scope_issues(p1a: dict | None, p1: dict | None, scene: dict, scene_id, anchors: dict[str, set[str]],
                 vehicles: set[str], person: Callable[[str], str | None]) -> list[Issue]:
    """Pass 1A: whoever is in frame stays in the panel's place, at no [anchor] of another place (`anchors`: place ->
    ids), the scene's others included, and on no vehicle seat when none of them is a vehicle; the shot's primary_target
    person is an actor."""
    places = scene_places(scene)
    own, listed = {area_of(p) for p in places}, ', '.join(places)
    focus = {p.get('panel_index'): _setup(p)[2] for p in (p1 or {}).get('panels', [])}
    issues = []
    for p in (p1a or {}).get('panels', []):
        idx, state = p.get('panel_index'), p.get('state') or {}
        actors = state.get('actors') or []
        shown = [a for a in actors if a.get('in_frame') is not False]
        at = {area_of(state.get('place') or '')} & own - vehicles or own  # from a car the street is seen
        here = set().union(*(anchors.get(p, set()) for p in at))
        elsewhere = {i: p for p, ids in anchors.items() if p not in at for i in ids - here}
        issues += [Issue(scene_id, idx, a.get('name') or '', f"[{i}] is an anchor of {elsewhere[i]}, " + (
                         f"not of this panel's place, {', '.join(at)}: use an anchor of it, or the other place"
                         if elsewhere[i] in own else
                         f"none of the scene's places ({listed}): stage them there, or out of frame"))
                   for a in shown for i in dict.fromkeys(BRACKETED.findall(a.get('position') or '')) if i in elsewhere]
        if not own & vehicles and (seated := [a.get('name') for a in shown
                                              if str(a.get('vehicle_position') or '').strip().lower() not in _NOT_SEATS]):
            issues.append(Issue(scene_id, idx, '', f"{', '.join(seated)} on a vehicle seat in frame, but none of the "
                                f"scene's places ({listed}) is a vehicle: stage them there (vehicle_position 'none')"))
        if (target := focus.get(idx)) and (who := person(target)) and who not in {
                person(n) for a in actors for n in (a.get('name'), a.get('visual_ref')) if n}:
            issues.append(Issue(scene_id, idx, target, f"{target} is the shot's primary_target but not in "
                                "state.actors: list them, in frame"))
    return issues


_WHERE = re.compile(r'(?:^|-)(?:behind|beside|near|inside|outside|at)-', re.I)  # a look named by a spot, not a state


def look_issues(p1a: dict | None, scene_id, looks: dict[str, list[str]]) -> list[Issue]:
    """Pass 1A: someone in their base look whose position or pose says every word of another look's label ('pinned under the
    pony' and <Name>-Pinned), once per look. looks: base ref -> its variations. An older bible's label that is a spot
    (<Name>-Behind-Boulder, a blood-soaked shirt) tells nothing: whoever crawls to the boulder is not shot yet."""
    def words(text: str) -> set[str]:
        return {w[:5] for w in re.findall(r'\w+', text.lower())}

    issues, seen = [], set()
    for p in (p1a or {}).get('panels', []):
        for a in (p.get('state') or {}).get('actors') or []:
            worn = a.get('visual_ref') or a.get('name') or ''
            said = words(f"{a.get('position') or ''} {a.get('pose') or ''}")
            for look in looks.get(worn, ()):
                if look not in seen and not _WHERE.search(look.removeprefix(worn)) \
                        and (label := words(look.removeprefix(worn))) and label <= said:
                    seen.add(look)
                    issues.append(Issue(scene_id, p.get('panel_index'), a.get('name') or '',
                                        f'is what {look} shows, but wears visual_ref {worn}: use {look} from the panel it '
                                        'begins in until it ends'))
    return issues


def unshown_issues(panels: list[dict], scene: dict, scene_id) -> list[Issue]:
    """Someone the plan's ACTION of a panel shows, an actor there, whom no panel of the scene frames; not one only heard
    there (their seed line marked off-screen)."""
    ordered, seen = sorted(panels, key=lambda p: p.get('panel_index', 0)), set()
    framed = {a.get('name') for p in ordered for a in (p.get('state') or {}).get('actors') or [] if a.get('in_frame') is not False}
    issues = []
    for panel, block in zip(ordered, panel_blocks(scene, len(ordered))):
        action = _ACTION.search(block)
        heard = [head for head, _ in _lines(' / '.join(_SEED.findall(block))) if off_screen_source(head) is not None]
        for name in [a.get('name') or '' for a in (panel.get('state') or {}).get('actors') or []] if action else ():
            if name not in framed | seen and names_person(name, action[1].lower()) \
                    and not any(names_person(name, h.lower()) for h in heard):
                seen.add(name)
                issues.append(Issue(scene_id, panel.get('panel_index'), name,
                                    "the plan's ACTION shows them here, but no camera of the scene frames them: in_frame "
                                    'true, placed where the view sees them, or another view in camera_position'))
    return issues


def call_issues(p1a: dict | None, scene_id) -> list[Issue]:
    """Pass 1A: two people on a call in one place at one panel are the two ends of it put together (REMOTE_PARTY);
    once per pair."""
    seen, issues = set(), []
    for p in (p1a or {}).get('panels', []):
        state = p.get('state') or {}
        talking = [a.get('name') for a in state.get('actors') or [] if _ON_CALL.search(' '.join(
            str(a.get(k) or '') for k in ('position', 'pose', 'parallel_action', 'motion_action')))]
        if len(talking) >= 2 and (pair := tuple(sorted(talking))) not in seen:
            seen.add(pair)
            issues.append(Issue(scene_id, p.get('panel_index'), '', f"{', '.join(pair)} are on a call in one place "
                                f"({state.get('place') or 'the scene'}): {REMOTE_PARTY}"))
    return issues


def _hook(panel: dict) -> str:
    return (panel.get('hook_type') or '').split('/')[0].strip().lower()  # 'cold_open/revelation'


def duration_issues(panel: dict, scene_id) -> list[Issue]:
    """A panel longer than its hook type's cap, or than the video model takes (the animator cut 13-15 s panels to
    10 s and their speech with them: Doppelganger S1P2/P5/P6 on wan-3.0), or shorter than CLIP_MIN_SECONDS."""
    idx, seconds, hook = panel.get('panel_index'), panel.get('duration'), _hook(panel)
    if not isinstance(seconds, (int, float)) or seconds <= 0:
        return []
    issues = []
    if (cap := HOOK_MAX_SECONDS.get(hook)) and seconds > cap:
        issues.append(Issue(scene_id, idx, '', f"a {hook} panel runs {seconds:g}s, over its {cap}s cap: shorten it"))
    if seconds < CLIP_MIN_SECONDS:
        issues.append(Issue(scene_id, idx, '', f"duration {seconds:g}s is under the {CLIP_MIN_SECONDS}s a clip needs to "
                                               "show a beat: lengthen it or merge it into a neighbour"))
    if seconds > (top := video_max_seconds()):
        issues.append(Issue(scene_id, idx, '', f"duration {seconds:g}s is over the {top}s clip the video model takes: "
                                               "split the beat across panels"))
    return issues


_BASE_MOVES = re.compile(rf'\b(?:{"|".join(MOVES)}|rise)(?:e?s)?\b', re.I)


def move_issues(panels: list[dict], scene_id, longest: bool = False) -> list[Issue]:
    """Someone whose own motion_action packs more moves than the panel's seconds hold (prompts.MOVE_BUDGET); `longest`:
    than the longest clip holds, so that no duration helps."""
    top, issues = video_max_seconds(), []
    for p in panels:
        seconds = top if longest else p.get('duration')
        for a in (p.get('state') or {}).get('actors') or [] if isinstance(seconds, (int, float)) else ():
            n = len(_BASE_MOVES.findall(ANCHOR.sub('', a.get('motion_action') or '')))
            if n >= MANY_MOVES and seconds < (need := n * MOVE_SECONDS):
                issues.append(Issue(scene_id, p.get('panel_index'), a.get('name'), f'makes {n} moves in {seconds:g}s, which take '
                                    f'{need:g}s: ' + ('keep what the clip holds, the rest goes on in the next panel' if longest else
                                                      f'lengthen duration to {min(need, top):g}s')))
    return issues


def architecture_issues(p1: dict | None, scene_id) -> list[Issue]:
    """Pass 1: adjacent panels with one shot scale, angle and primary focus are a jump cut; a panel over its hook
    type's or the video model's length; a close shot whose camera travels or turns."""
    panels = (p1 or {}).get('panels', [])
    return [Issue(scene_id, b.get('panel_index'), '', f"repeats panel {a.get('panel_index')}'s shot scale, angle and "
                                                      "focus: change the scale, angle or subject")
            for a, b in zip(panels, panels[1:]) if all(setup := _setup(a)) and setup == _setup(b)] + \
        [i for p in panels for i in duration_issues(p, scene_id)] + \
        [Issue(scene_id, p.get('panel_index'), '', f"a {_setup(p)[0]} with a {movement(p)} camera: a close shot is Static "
                                                   "or a slow Dolly-in / Dolly-out")
         for p in panels if _setup(p)[0] in ('CU', 'ECU') and movement(p) in _CLOSE_MOVES]


_SCALE_SPREAD = 6, 3  # a scene of this many panels uses at least this many scales


def scale_issues(p1: dict | None, scene_id, previous: list[str] = ()) -> list[Issue]:
    """Pass 1, prompts.SCALE_RHYTHM: a run over SCALE_RUN panels at one scale, a long scene on too few scales, a cut
    to the scale the previous scene ended on (but an arc_pickup's match cut), or the previous scene's sequence again."""
    panels = sorted((p1 or {}).get('panels', []), key=lambda p: p.get('panel_index', 0))
    scales = [p.get('scale') or '' for p in panels]
    issues, run = [], 1
    for i in range(1, len(scales)):
        run = run + 1 if scales[i] and scales[i] == scales[i - 1] else 1
        if run == SCALE_RUN + 1:
            issues.append(Issue(scene_id, panels[i].get('panel_index'), '',
                                f"the {run}th {scales[i]} in a row: at most {SCALE_RUN} panels at one scale"))
    if len(scales) >= _SCALE_SPREAD[0] and len(set(filter(None, scales))) < _SCALE_SPREAD[1]:
        issues.append(Issue(scene_id, 'scene', '', f"{len(scales)} panels on {len(set(scales))} scale(s): use at "
                                                   f"least {_SCALE_SPREAD[1]} (WS or MS, CU, ECU)"))
    if previous and scales and scales[0] == previous[-1] and 'pickup' not in (panels[0].get('hook_type') or ''):
        issues.append(Issue(scene_id, panels[0].get('panel_index'), '',
                            f"opens on {scales[0]}, the scale the previous scene ended on: cut to another"))
    if previous and scales == list(previous):
        issues.append(Issue(scene_id, 'scene', '', f"repeats the previous scene's scales {' '.join(scales)}"))
    return issues


def count_issues(result: dict | None, count: int, scene_id) -> list[Issue]:
    n = len({p.get('panel_index') for p in (result or {}).get('panels') or []})  # one numbered twice is one lost
    return [Issue(scene_id, 'scene', '', f"{n} panels: write exactly {count}")] if n != count else []


_CLOSE = frozenset({'CU', 'ECU', 'MCU'})


def _reveals(p1: dict | None) -> list[tuple[dict, dict | None]]:
    panels = sorted((p1 or {}).get('panels', []), key=lambda p: p.get('panel_index', 0))
    return [(p, nxt) for p, nxt in zip(panels, [*panels[1:], None])
            if 'revelation' in {part.strip().lower() for part in (p.get('hook_type') or '').split('/')}]


def _face_of(panel: dict | None, person: Callable[[str], str | None], revealed: str | None) -> bool:
    if not panel:
        return False
    scale, _, target = _setup(panel)
    return (scale or panel.get('scale')) in _CLOSE and (who := person(target or '')) is not None and who != revealed


def reveal_issues(p1: dict | None, scene_id, person: Callable[[str], str | None]) -> list[Issue]:
    """Pass 1: a revelation neither framed on nor followed by the recogniser's face (Sniper S4). `person` maps a
    focus target to its character ref, None for a thing."""
    issues = []
    for p, nxt in _reveals(p1):
        focus = (p.get('drama_requirements') or {}).get('focus_priority') or {}
        target, watcher = person(focus.get('primary_target') or ''), person(focus.get('secondary_target') or '')
        revealed = target if watcher and watcher != target else None
        if not (_face_of(p, person, revealed) or _face_of(nxt, person, revealed)):
            issues.append(Issue(scene_id, p.get('panel_index'), '', f"revelation of {focus.get('primary_target')!r} with "
                                f"no reaction: make the next panel (add one after the last) a CU, ECU or MCU whose primary_target is "
                                f"{watcher or 'the person who recognises it'}"))
    return issues


def reveal_speech_issues(p3: dict | None, p1: dict | None, scene_id) -> list[Issue]:
    """Pass 3, captions off: a revelation whose panel and the next are silent (Sniper S4). A note, never a retry: asked for
    a line, the model made up all five Oldie had ('Теперь он видит магнум.')."""
    if style_limits.CAPTIONS:
        return []
    said = {p.get('panel_index') for p in (p3 or {}).get('panels', [])
            if (p.get('dialogue') or '').strip() or (p.get('voiceover') or '').strip()}
    return [Issue(scene_id, p.get('panel_index'), '', "a revelation with no captions and no line: check that the "
                                                      "picture alone says what is recognised")
            for p, nxt in _reveals(p1) if not {p.get('panel_index'), (nxt or {}).get('panel_index')} & said]


_PATH = re.compile(rf'(?<!from )\b(?i:to|into|onto|across|through|past)\s+(?:the\s+)?{ANCHOR.pattern}')
_ANCHOR_ID = rf'\[?({ANCHOR_ID_BODY})\b'
_CAMERA_AT = re.compile(r'\b(?i:at|near|by|from|beside|behind|inside|on|in)\s+(?:the\s+)?' + _ANCHOR_ID)


def lens_issues(panels: list[dict], scene_id) -> list[Issue]:
    """Pass 1B: a motion_action to or across the camera's anchor runs into the lens (Sniper S2P3)."""
    issues = []
    for p in panels:
        camera = (p.get('camera_position') or '').strip()
        if not (at := _CAMERA_AT.search(camera) or re.match(_ANCHOR_ID, camera)):
            continue
        actions = [p.get('motion_action') or '', *(a.get('motion_action') or ''
                                                   for a in (p.get('state') or {}).get('actors') or [])]
        if at[1] in {a for text in actions for a in _PATH.findall(text)}:
            issues.append(Issue(scene_id, p.get('panel_index'), '', f"motion_action moves to [{at[1]}], where "
                                f"camera_position stands the camera: the mover runs into the lens; stand the camera "
                                "where it sees the move pass or go away (behind the mover, beside the path)"))
    return issues


def speech_issues(panel: dict, scene_id) -> list[Issue]:
    """Pass 3 dialogue the video model voices wrong: two speakers on one line (one voice read both), a line over
    DIALOGUE_WORDS, any dialogue on a pivot panel (voiceover only). A speaker out of frame is an off-screen voice
    (prompts.OFF_SCREEN_VOICE; animation.voices keeps the lips in frame still)."""
    idx, dialogue = panel.get('panel_index'), panel.get('dialogue') or ''
    lines = speaker_lines(dialogue)
    issues = []
    if dialogue.strip() and _hook(panel) == 'pivot':
        issues.append(Issue(scene_id, idx, '', "a pivot panel has no dialogue: make it voiceover (inner monologue)"))
    if len(lines) > sum(bool(raw.strip()) for raw in dialogue.splitlines()):
        issues.append(Issue(scene_id, idx, '', "two speakers on one dialogue line: put each speaker's line on its own line"))
    for head, text in lines:
        name = re.sub(r"\s*\([^)]*\)\s*$", '', head)
        if (words := len(text.split())) > style_limits.DIALOGUE_WORDS:
            issues.append(Issue(scene_id, idx, name, f"dialogue line has {words} words, over {style_limits.DIALOGUE_WORDS}: condense "
                                                     "it into a shorter complete sentence, or give each sentence a line of its "
                                                     "own, speaker label repeated, in this panel; drop no sentence"))
    return issues


LOST_LINE = 'the seed line'
OVER_VOICED = 'speech no clip holds: '
_SEVERELY_OVER = 1.5  # times the voice budget: a longer clip or a line moved on no longer saves it
_UNSPOKEN = re.compile(r'\bVO\b|voice-?\s?over|\b(?:inner|thought|thinks|narrat\w*)\b', re.I)
_SAID_SHARE = 0.5  # of a seed sentence's words: Pass 3 may tighten a line, not replace it


def _line_words(text: str) -> set[str]:
    return {w[:_STEM] for w in re.findall(r'\w+', re.sub(r"[’']", '', (text or '').lower().replace('ё', 'е')))}


def _name_of(head: str) -> str:
    return re.sub(r'\s*\([^)]*\)\s*$', '', head.strip().rstrip(':')).strip()


PLANNED = 'is not its block of the plan'
_BARE_SHARE = 0.8  # of a speakerless line's words in its block's spoken lines: the line, not a thought beside it


def name_speakers(p1: dict | None, scene: dict) -> None:
    """A Pass 1 seed that gives its block's lines without who says them, or two speakers' run into one line, is the
    block's own seed: a retry for the names alone moved another scene's beat in (Unforgiven S1 P5)."""
    panels = sorted((p1 or {}).get('panels', []), key=lambda p: p.get('panel_index', 0))
    for panel, block in zip(panels, panel_blocks(scene, len(panels))):
        planned = ' / '.join(s.strip() for s in _SEED.findall(block))
        told = [line for head, line in _lines(planned) if head and not _UNSPOKEN.search(head)]
        said = _lines(seed := panel.get('dialogue_seed') or '')
        words = _line_words(' '.join(told))
        bare = [_line_words(line) for head, line in said if not head]
        run_on = said and len(_PARTS.split(seed)) < len(told) and len(words & _line_words(seed)) >= _BARE_SHARE * len(words)
        if run_on or any(bare) and all(len(b & words) >= _BARE_SHARE * len(b) for b in bare):
            panel['dialogue_seed'] = planned


def planned_issues(p1: dict | None, scene: dict, scene_id) -> list[Issue]:
    """Pass 1 against the plan's P-blocks, one per panel (prompts.PLANNED_PANELS): a spoken line of the block that
    neither its panel nor a neighbour seeds, or one seeded that none of their blocks holds. A voiceover may be the
    style's own."""
    panels = sorted((p1 or {}).get('panels', []), key=lambda p: p.get('panel_index', 0))
    blocks = panel_blocks(scene, len(panels))

    def spoken(seeds: list[tuple[int, str, bool]]) -> list[str]:
        return [line for _, line, vo in seeds if not vo]

    plan = [spoken(_seeds({'scene_instructions': b})) for b in blocks]
    seeds = [[(head, line) for head, line in _lines(p.get('dialogue_seed') or '') if not _UNSPOKEN.search(head)]
             for p in panels]
    said = [[part for _, line in lines for part in line.split(' / ')] for lines in seeds]

    def lacks(lines: list[list[str]], i: int, line: str) -> bool:
        words = _line_words(line)
        near = set().union(*(_line_words(x) for near in lines[max(0, i - 1):i + 2] for x in near))
        return cyrillic(line) == cyrillic(' '.join(sum(lines, [line]))) and len(words & near) < _SAID_SHARE * len(words)

    issues = []
    for i, (panel, block) in enumerate(zip(panels, blocks)):
        lost = [x for x in plan[i] if lacks(said, i, x)]
        foreign = [line for head, line in seeds[i] if head and lacks(plan, i, line)]
        if lost or foreign:
            issues.append(Issue(scene_id, panel.get('panel_index'), '', f"{PLANNED}:" + (
                f" it leaves out {', '.join(f'«{x}»' for x in lost)}." if lost else '') + (
                f" {', '.join(f'«{x}»' for x in foreign)} is no line of it." if foreign else '')
                + f" Write motion_intent and dialogue_seed from this block alone:\n{block.strip()}"))
    return issues


def kept_issues(p3: dict | None, p1: dict | None, scene_id,
                speaker: Callable[[str], str | None] | None = None) -> list[Issue]:
    """A spoken sentence of a panel's dialogue_seed that Pass 3 speaks neither there nor in the next panel (the voice
    budget may push it on): dropped, moved elsewhere or made voiceover. Sevens.07 S2: a lint retry lost 'Are you a
    Victim?' and 'No.', and let Frelaine say Janet's name before she gave it. A thought, or a line whose speaker the
    seed does not name, may be condensed and voiced either way: it is lost when neither panel has a content word of it. A
    line in another script is a translation, not compared."""
    who = speaker or (lambda name: None)
    panels, issues = _by_index(p3), []
    voices = ' '.join(f"{p.get('voiceover') or ''} {p.get('dialogue') or ''}" for p in panels.values())
    spoken = {i: [(who(_name_of(head)), _line_words(text)) for head, text in speaker_lines(p.get('dialogue'))]
              for i, p in panels.items()}

    def says(idx, name: str | None, words: set[str]) -> bool:
        said = set().union(*(w for ref, w in spoken.get(idx, []) if not (ref and name and ref != name)))
        return len(words & said) >= _SAID_SHARE * len(words)

    def unvoiced(idx, line: str) -> bool:
        p = panels.get(idx) or {}
        return invented_vo(line, _plan_stems(f"{p.get('voiceover') or ''} {p.get('dialogue') or ''}"))

    for idx, skeleton in _by_index(p1).items():
        if idx not in panels:
            continue
        pivot = 'pivot' in (_hook(skeleton), _hook(panels[idx]))
        voiceover = panels[idx].get('voiceover') or ''
        for head, line in _lines(skeleton.get('dialogue_seed') or ''):
            if voices.strip() and cyrillic(line) != cyrillic(voices):
                continue
            if not head or _UNSPOKEN.search(head):
                if unvoiced(idx, delivery(line)[0]) and unvoiced(idx + 1, delivery(line)[0]):
                    issues.append(Issue(scene_id, idx, '', f"the seed's voice «{line}» is gone: a thought or narration "
                                        "is this panel's voiceover, a spoken line its dialogue"))
                continue
            if pivot:
                continue
            name = who(_name_of(head))
            for sentence in _SENTENCE.split(line):
                words = _line_words(delivery(sentence)[0])
                if not words or says(idx, name, words) or says(idx + 1, name, words):
                    continue
                thought = len(words & _line_words(voiceover)) >= _SAID_SHARE * len(words)
                now = 'is voiceover now' if thought else next(
                    (f'is in panel {i} now' for i in spoken if says(i, name, words)), 'is gone')
                issues.append(Issue(scene_id, idx, _name_of(head), f"{LOST_LINE} «{sentence}» {now}: {_name_of(head)} "
                                    "speaks it in this panel's dialogue, in the seed's order, marked off-screen when "
                                    "the shot does not show them"))
    return issues


def lost_line(issue) -> bool:
    """A kept_issues finding: it outweighs the others, so a retry never pays for them with a line."""
    return issue.message.startswith(LOST_LINE)


def speech_weight(issue) -> int:
    """How far a Pass 3 finding outweighs the rest: any lost line over all the speech no clip holds, so a retry cuts
    only what no seed gives."""
    return 100 * lost_line(issue) + issue.message.startswith(OVER_VOICED)


def _unseeded(panel: dict, p1: dict | None) -> list[str]:
    """The sentences of a panel's dialogue that no dialogue_seed of the scene holds: the first to go over the budget.
    One in another script than the seeds is a translation, not compared."""
    lines = [line for p in _by_index(p1).values() for _, line in _lines(p.get('dialogue_seed') or '')]
    seeds, script = [_line_words(line) for line in lines], cyrillic(' '.join(lines))
    return [s for _, text in speaker_lines(panel.get('dialogue')) for s in _SENTENCE.split(text)
            if cyrillic(s) == script and (words := _line_words(s)) and not any(len(words & seed) >= _SAID_SHARE * len(words) for seed in seeds)]


def _face_ecu(p1_panel: dict, state: dict) -> str | None:
    """An ECU's target when it is a face; an ECU of hands or a prop frames them."""
    scale, _, target = _setup(p1_panel)
    target, st = (target or '').lower(), state.get('state') or {}
    named = lambda items, *keys: any(n.lower() in target for x in items for k in keys if (n := x.get(k)))
    if scale != 'ECU' or _BELOW_CHIN.search(target) or part_shot(p1_panel) or named(st.get('props', []), 'name'):
        return None
    return target if _FACE.search(target) or named(st.get('actors', []), 'name', 'visual_ref') else None


# The motion's verb, done (prompts.JUST_BEFORE): Shekley S2P7 'lowers the handset' started on 'handset lowered at waist
# height', S9P6 'collapses over the coffee table' on him already lying. verb → its completed form
_DONE = {'lower': 'lowered', 'raise': 'raised', 'lift': 'lifted', 'open': 'opened|flung open|swung open',
         'close': 'closed|shut', 'shut': 'shut', 'slam': 'slammed', 'jerk': 'jerked', 'drop': 'dropped',
         'throw': 'thrown', 'toss': 'tossed', 'insert': 'inserted', 'draw': 'drawn', 'grab': 'grabbed',
         'pull': 'pulled', 'push': 'pushed', 'slide': 'slid', 'set': 'set down'}
_FALLS = re.compile(r'\b(?:collapses?|(?<!hammer )(?<!rises and )(?<!rise and )falls?(?!(?:\s+\w+)?\s+(?:asleep|silent|quiet|still|in\s+love))|slumps?|lies\s+down|sinks?\s+to\s+the\s+floor'
                    r'|(?:crash(?:es)?|toppl(?:e|es))\s+(?:down|over|onto|back\w*|forward))\b', re.I)
_BEAT = re.compile(r'\d+(?:\.\d+)?\s*s?\s*(?:→|->|–|-)\s*(\d+(?:\.\d+)?)\s*s\b([^\n]*)')  # '1.6s→2.4s: …' → its end, its text
_IMPACT = re.compile(r'\b(?:muzzle\s+flash|gunshot|(?:squeezes|pulls)\s+the\s+trigger|bullet\s+(?:hits|strikes|impact)'
                     r'|(?:punch|blow|fist|kick)\s+(?:lands|connects|strikes))\b', re.I)
_FILLER = frozenset({'his', 'her', 'their', 'the', 'a', 'an', 'its', 'back', 'up', 'down', 'out', 'and', 'with',
                     'toward', 'towards', 'onto', 'into', 'from', 'off', 'fully', 'slightly'})


def done_issues(motion: str, start: str, scene_id, idx) -> list[Issue]:
    """visual_start showing the motion already done: its verb completed next to the same object, or the fall the
    motion performs already lying (prompts.JUST_BEFORE)."""
    issues = []
    for verb, done in _DONE.items():
        for m in re.finditer(rf'\b{verb}(?:s|es)?\b((?:\s+[\w-]+){{1,4}})', motion, re.I):
            things = {w for w in re.findall(r'[\w-]+', m.group(1).lower()) if w not in _FILLER and len(w) > 2}
            for d in re.finditer(rf'\b(?:{done})\b', start, re.I):
                if re.search(r'\b(?:not|never)(?:\s+yet)?\s*$', start[:d.start()], re.I):  # 'not yet pushed'
                    continue
                clause = start[max(start.rfind(c, 0, d.start()) for c in ',;\n') + 1:
                               min((i for c in ',;\n' if (i := start.find(c, d.end())) >= 0), default=len(start))]
                near = set(re.findall(r'[\w-]+', clause.lower()))  # its own clause: not 'chin raised' by a pistol
                if things & near:
                    issues.append(Issue(scene_id, idx, '', f"visual_start shows the {' '.join(sorted(things & near))} "
                                                           f"already {d.group(0)}, the end of '{m.group(0).strip()}': "
                                                           "show the instant before the motion"))
                    break
    if _FALLS.search(motion) and re.search(r'\blying\b', start):
        issues.append(Issue(scene_id, idx, '', "visual_start shows them lying, where the motion falls: show the "
                                               "instant before the fall"))
    return issues


_DOWN = re.compile(r'\b(?:lying|sprawled|supine|prone|collapsed)\b', re.I)


# a missile or a blade reaching flesh, not 'strikes the dust beside him'
_HIT = re.compile(r'\b(?:bullets?|slugs?|shots?|arrows?|blades?|kni(?:fe|ves)|swords?)\s+(?:\w+\s+)?'
                  r'(?:strikes?|hits?|pierces?|enters?|rips? (?:into|through)|tears? (?:into|through)|punch(?:es)? (?:into|through)|slams? into)\s+'
                  r'(?:him|her|them|(?:his|her|their|the)\s+(?:\w+\s+)?(?:gut|belly|stomach|abdomen|chest|torso|side|back|shoulder|neck|throat|'
                  r'head|face|arm|leg|thigh|knee|hand|heart|ribs?))\b', re.I)
_WOUND = re.compile(r'\b(?:blood\w*|bleeding|wound\w*|gut-?shot|gash\w*)\b', re.I)


def hit_issues(p1a: dict | None, scene_id, refs: dict[str, dict]) -> list[Issue]:
    """Pass 1A: a bullet or blade reaches someone's body, but they stay in a look without the wound, though a wounded one
    is cast (prompts.AS_TOLD)."""
    def wounded(ref: str) -> bool:
        return bool(_WOUND.search(f"{ref} {(refs.get(ref) or {}).get('visual_desc') or ''}"))

    return [Issue(scene_id, p.get('panel_index'), a['name'],
                  f"«{hit[0]}», but they stay in {worn}, with no wound: name the change, 'into {looks[0]}', or, when the "
                  "source names no hit on the body here, play only what it tells ('jerks and goes down')")
            for p in (p1a or {}).get('panels', []) for a in (p.get('state') or {}).get('actors') or []
            if a.get('name') and (hit := _HIT.search(a.get('motion_action') or ''))
            and not wounded(worn := a.get('visual_ref') or a['name']) and not ledger.end_look(p, a)
            and (looks := [v for v in (refs.get(a['name']) or {}).get('variations') or [] if wounded(v)])]


def aftermath_issues(state: dict, start: str, scene_id, idx, before: dict | None = None) -> list[Issue]:
    """visual_start's own line of an actor whose motion_action falls has them already down (prompts.PANEL_MOMENTS),
    unless they were down in the previous panel's state (`before`)."""
    down_before = {a.get('name') for a in (before or {}).get('actors') or []
                   if (a.get('placement') or {}).get('posture') == 'lying' or _DOWN.search(a.get('pose') or '')}
    return [Issue(scene_id, idx, name, f"visual_start has them already {down[0]}, the end of the fall their "
                                       "motion_action performs: show them on their feet, thrown off balance")
            for a in state.get('actors') or [] if (name := a.get('name')) and name not in down_before and _FALLS.search(a.get('motion_action') or '')
            and (line := re.search(rf'^{re.escape(name)}(?:-[\w-]+)?\s*:[^\n]*', start, re.M))
            and (down := _DOWN.search(line[0]))]


def fall_issues(panels: list[dict], scene_id, posture: Callable[[dict], str | None]) -> list[Issue]:
    """An actor lying from the start of the panel whose own motion_action makes them fall, up in the panel before
    (prompts.JUST_BEFORE): the fall is lost in the cut. posture: an actor's posture as the panel starts."""
    issues, before = [], {}
    for p in sorted(panels, key=lambda p: p.get('panel_index') or 0):
        now = {a['name']: posture(a) for a in (p.get('state') or {}).get('actors') or [] if a.get('name')}
        issues += [Issue(scene_id, p.get('panel_index'), a['name'], "starts the panel lying, but falls during it: the "
                         "posture is the one before the fall (standing, thrown off balance)")
                   for a in (p.get('state') or {}).get('actors') or []
                   if (name := a.get('name')) in before and now[name] == 'lying' != before[name]
                   and _FALLS.search(a.get('motion_action') or '')]
        before = now
    return issues


# what puts someone down: a fall of their own, or a blast's throw; not a fall told of another ('as Ned falls'), of an arm
# ('fall to his sides', 'lets it fall'), nor an id ('[slump-spot]')
_DOWNED = re.compile(rf"(?<!-)(?<!\blets\s)(?:{_FALLS.pattern})(?!-)(?!\s+(?:open\b|to\s+(?:his|her|their)\s+sides?\b))"
                     r"|\b(?:is|are|gets?)\s+(?:thrown|flung|hurled|knocked|blown)\b(?!\s+off\s+balance)", re.I)
_ELSES = re.compile(r'\b(?:as|while|when|until|before|lets?)\s+[^,;]*$', re.I)
_GETS_UP = re.compile(r"\b(?:rises?|stands?|gets?\s+up|(?:jumps?|leaps?|scrambles?|climbs?|springs?)\s+(?:up|(?:back\s+)?(?:on)?to\s+(?:his|her|their)\s+feet)"
                      r"|(?:pushes|pulls|picks)\s+(?:him|her|them)sel(?:f|ves)\s+up|catch(?:es)?\s+(?:him|her|them)sel(?:f|ves))\b", re.I)


def _left_down(action: str) -> str:
    """The words of an action from the fall or throw it ends in; '' when it has none or they get up again."""
    falls = [m.start() for m in _DOWNED.finditer(action) if not _ELSES.search(action[:m.start()])]
    return action[falls[-1]:] if falls and not _GETS_UP.search(action[falls[-1]:]) else ''


def _across_cuts(panels: list[dict]) -> Iterator[tuple[dict, dict, dict]]:
    """(panel, actor, the same actor in the panel before) wherever both panels are in one place with no time cut."""
    for last, p in pairwise(sorted(panels, key=lambda p: p.get('panel_index') or 0)):
        before, now = last.get('state') or {}, p.get('state') or {}
        if before.get('place') == now.get('place') and not now.get('time_cut'):
            was = {a['name']: a for a in before.get('actors') or [] if a.get('name')}
            yield from ((p, a, was[a['name']]) for a in now.get('actors') or [] if a.get('name') in was)


_SWITCHES = re.compile(r'\b(?:switch|swap|transfer|shift|pass|tak|draw|pick|grab|toss|hand|put|catch|sheath|drop)\w*\b', re.I)


def switched_hand_issues(p1a: dict | None, scene_id) -> list[Issue]:
    """A prop in the other hand of the same person than in the panel before, which no action of theirs moved: on screen it
    jumps across the cut (props[].hand)."""
    issues, last = [], {}
    for p in sorted((p1a or {}).get('panels', []), key=lambda p: p.get('panel_index') or 0):
        state, now = p.get('state') or {}, {}
        for prop in state.get('props') or []:
            name, hand = prop.get('name'), prop.get('hand')
            if not name or not hand or not (who := prop_holder(state, name)):
                continue
            action = next((a.get('motion_action') or '' for a in state['actors'] if a.get('name') == who), '')
            now[name] = who, hand, f"{action} {prop.get('prop_change') or ''}"
            was = last.get(name)
            if was and was[0] == who and was[1] != hand and not state.get('time_cut') and not _SWITCHES.search(was[2]):
                issues.append(Issue(scene_id, p.get('panel_index'), who, f"{name} is in the {hand} hand(s), in the panel before in "
                                                                         f"the {was[1]}, and nothing moved it: keep `hand` {was[1]!r}"))
        last |= now
    return issues


_STEERS = re.compile(r'\b(?:sail|oar|row|steer|helm|rudder|moor|beach|haul|pull|push|turn|swing|swung|drift|driv|park|sweep|swept|drag|'
                     r'land|dock|door|hatch|light|furl|lower|hoist|rais|veer|revers|circl|speed|anchor|engine|motor)\w*', re.I)


def vehicle_issues(p1a: dict | None, scene_id, lookup=lambda name: None) -> list[Issue]:
    """A vehicle whose heading or condition is another than in the panel before, which nothing done there changed
    (prompts.VEHICLE_STATE): a sail that comes and goes across the cuts. A small boat no panel has told the heading of, or one
    only 'on' a wide sheet of water, or whose sail is not as its card has it."""
    issues, last, asked, afloat, rigged = [], {}, set(), set(), set()
    for p in sorted((p1a or {}).get('panels', []), key=lambda p: p.get('panel_index') or 0):
        state = p.get('state') or {}
        moves = ' '.join(a.get('motion_action') or '' for a in state.get('actors') or [])
        for prop in state.get('props') or []:
            now = {f: prop[f] for f in ('heading', 'condition') if prop.get(f)}
            place, was, did = last.get(prop.get('name'), (None, {}, ''))
            if place == state.get('place') and not state.get('time_cut') and not _STEERS.search(did):
                issues += [Issue(scene_id, p.get('panel_index'), prop['name'], f"{f} {now[f]!r}, in the panel before {was[f]!r}, and "
                                 "nothing there turned or re-rigged it: copy it") for f in now if was.get(f, now[f]) != now[f]]
            boat = prop.get('name') or '', state.get('place')
            if 'heading' not in now and not (place == state.get('place') and was.get('heading')) and boat not in asked and is_boat(boat[0], lookup):
                asked.add(boat)
                issues.append(Issue(scene_id, p.get('panel_index'), boat[0], "no `heading`: say the [anchor-id] its bow points at, the same "
                                    "in every panel until an action turns it"))
            anchors = location_anchors(state.get('place') or '', lookup) if boat not in afloat and is_boat(boat[0], lookup) else None
            if (is_boat(boat[0], lookup) and boat not in rigged and (now_set := sail(prop.get('condition') or ''))
                    and (drawn := sail((lookup(boat[0]) or lookup(f'{boat[0]}-Exterior') or {}).get('visual_desc') or '')) not in ('', now_set)):
                rigged.add(boat)
                issues.append(Issue(scene_id, p.get('panel_index'), boat[0], f"sail {now_set}, its picture shows it {drawn}: keep it "
                                    "as pictured, in a flashback too"))
            if anchors and anchors.get('room_m') and (sheet := adrift(prop, anchors)):
                afloat.add(boat)
                issues.append(Issue(scene_id, p.get('panel_index'), boat[0], f"[{sheet}] is the whole water: say what it lies by, "
                                    f"'afloat on [{sheet}] close under [anchor-id]'"))
            if now:
                last[prop.get('name')] = state.get('place'), {**was, **now}, f"{moves} {prop.get('prop_change') or ''}"
    return issues


_HIDDEN_PART = re.compile(r"\b(?:no|without(?:\s+an?|\s+any)?)\s+(?:[\w'’-]+\s+){0,2}?(head|face|neck|torso|body|hair|mouth|arms?|hands?|legs?|feet|"
                          r"tail|wings?)(?=\s*(?:[,.;]|$|or\b|and\b|visible\b|shown\b|seen\b))", re.I)


def hidden_part_issues(p1a: dict | None, scene_id, refs: dict) -> list[Issue]:
    """Someone moves a part of the body their look says it hides, with no look to change into: the video model draws it from
    nothing (prompts.PANEL_MOMENTS: 'into <variation>' brings the second card)."""
    issues = []
    for p in (p1a or {}).get('panels', []):
        for a in (p.get('state') or {}).get('actors') or []:
            look = a.get('visual_ref') or a.get('name') or ''
            card, action = refs.get(look) or {}, a.get('motion_action') or ''
            parts = {m.lower() for m in _HIDDEN_PART.findall(card.get('visual_desc') or '')}
            shown = next((x for x in sorted(parts) if re.search(rf"\b(?:his|her|its|their|own)\s+(?:[\w-]+\s+){{0,2}}?{x}\b", action, re.I)), None)
            if not shown or ledger.end_look(p, a):
                continue
            base = card.get('character_ref') or look
            others = [n for n in (base, *((refs.get(base) or {}).get('variations') or [])) if n != look]
            issues.append(Issue(scene_id, p.get('panel_index'), a.get('name'), f"motion_action shows their {shown}, which the look "
                                f"{look} hides: name the look it brings, 'into <variation>'{f' ({', '.join(others)})' if others else ''}, "
                                "or keep it out of the action"))
    return issues


def landed_issues(panels: list[dict], scene_id, posture: Callable[[dict], str | None]) -> list[Issue]:
    """Someone whose action ends in a fall or a throw opens the next panel on their feet (prompts.PANEL_MOMENTS); a panel
    that performs the fall itself opens before it (prompts.CUT_ON_IMPACT). Stated to end down, they are `ended_issues`'."""
    return [Issue(scene_id, p.get('panel_index'), a['name'], f"the panel before ends with «{fall[:40]}», but they start this one "
                  "standing: start it where they landed, lying or seated on the floor slumped against what stopped them, or let "
                  "that motion_action get them up")
            for p, a, was in _across_cuts(panels)
            if posture(a) == 'standing' and was.get('end_posture') in (None, '', 'standing')
            and (fall := _left_down(was.get('motion_action') or '')) and not _DOWNED.search(a.get('motion_action') or '')]


def ended_issues(panels: list[dict], scene_id, posture: Callable[[dict], str | None]) -> list[Issue]:
    """Someone who opens a panel seated, standing or lying where the panel before states another of these as their
    end_posture."""
    return [Issue(scene_id, p.get('panel_index'), a['name'], f"ended the panel before {end} (end_posture) and starts this one "
                  f"{pose}: start it {end}, and let its motion_action do any change")
            for p, a, was in _across_cuts(panels)
            if (end := was.get('end_posture')) != (pose := posture(a)) and {end, pose} <= _SETTLED]


def down_issues(panels: list[dict], scene_id, posture: Callable[[dict], str | None]) -> list[Issue]:
    """Whoever opens a panel in another posture than the last one's fall or end_posture leaves them in, or already fallen."""
    return [i for check in (fall_issues, landed_issues, ended_issues) for i in check(panels, scene_id, posture)]


_SETTLED = frozenset({'standing', 'seated', 'lying'})
_SHIFTS = re.compile(rf"{_POSTURE_DONE.pattern}|{_MOVE.pattern}|{_FALLS.pattern}|\b(?:up|down|onto|into|off|out\s+of)\b"
                     r"|\b(?:walk|step|stride|rise|climb|jump|leap|lunge|stagger|embrac|hug)\w*", re.I)
# ... and into a seat or saddle: rising or running to it is not getting on
_SITS = re.compile(r"\b(?:sit|sat|seat|mount|climb|sink|sank|slump|settle|drop|lower|swing|swung|slide|slid|perch|squat|board|fall|fell"
                   r"|collapse|tumble|rid|straddl|take|enter|sprawl|scoot|flop)\w*|\bgets?\s+(?:in|on|back|behind)|\bastride|\bdown\b"
                   r"|\b(?:in|on)to\s+(?:[\w'’-]+\s+){0,3}\[?[\w-]*(?:seat|chair|saddle|sofa|couch|bench|bed|stool|car|cab|truck)", re.I)


def posture_issues(panels: list[dict], scene_id, posture: Callable[[dict], str | None]) -> list[Issue]:
    """Someone seated, standing or lying who opens the next panel of the same place in another of these, with no time
    cut, while their motion_action in the panel before did nothing of the kind: the change is lost in the cut, or this
    panel's own motion_action performs it from its end (Doppelganger S1P9: he 'rises out of his armchair', placed
    standing). A stated end_posture is `ended_issues`'."""
    issues, before = [], {}
    for p in sorted(panels, key=lambda p: p.get('panel_index') or 0):
        state = p.get('state') or {}
        now = {a['name']: (posture(a), a.get('motion_action') or '', state.get('place'))
               for a in state.get('actors') or [] if a.get('name')}
        ended = {a['name'] for a in state.get('actors') or [] if a.get('name') and a.get('end_posture') in POSTURES}
        for name, (pose, action, place) in now.items():
            was, did, there = before.get(name, (None, '', place))
            if state.get('time_cut') or was == pose or not {was, pose} <= _SETTLED or there != place \
                    or (_SITS if pose == 'seated' else _SHIFTS).search(did) or pose == 'lying' and _FALLS.search(action):  # fall_issues
                continue
            if pose == 'seated' and _SHIFTS.search(did):
                issues.append(Issue(scene_id, p.get('panel_index'), name, "starts this panel seated, but the panel before never "
                                    "sits them down: start it standing at the seat, a hand on it, and let motion_action get them on"))
                continue
            issues.append(Issue(scene_id, p.get('panel_index'), name, f"was {was} and starts this panel {pose}: " + (
                f"its motion_action performs the change, so place them {was}" if _SHIFTS.search(action) else
                f"nothing in the panel before gets them there; keep them {was}, or let a motion_action do it")))
        before = {n: v for n, v in now.items() if n not in ended}
    return issues


_SHOT = re.compile(rf'{_IMPACT.pattern}|\b(?:fires|shoots|discharges|(?:the|a|single|rifle|pistol)\s+shot'
                   r'|(?:punches|stabs)\s+(?!the\s+air)'
                   r'|(?:throws|hurls|flings|looses)\s+(?:[\w-]+\s+){0,3}(?:[\w-]+-)?(?:shurikens?|kni(?:fe|ves)|daggers?|darts?|axes?|spears?|arrows?|'
                   r'grenades?|rocks?|stones?))\b', re.I)


def packed_fall_issues(p1: dict | None, scene_id) -> list[Issue]:
    """Pass 1: one motion_intent with both the shot or blow and the fall it causes (prompts.CUT_ON_IMPACT): Sevens.07
    S5P5 fired, hit, staggered and toppled him in one clip."""
    return [Issue(scene_id, p.get('panel_index'), '', "motion_intent holds both the hit and the fall: end this panel on "
                  "the hit and give the whole fall to the next one; to free a panel, merge two quieter neighbours")
            for p in (p1 or {}).get('panels', []) if _SHOT.search(motion := p.get('motion_intent') or '') and _FALLS.search(motion)]


def impact_issues(p3: dict | None, p1: dict | None, scene_id) -> list[Issue]:
    """A clip that runs on over IMPACT_HOLD_SECONDS after its shot or blow while the next panel performs the fall
    (prompts.CUT_ON_IMPACT)."""
    skeletons, issues = _by_index(p1), []
    for p in (p3 or {}).get('panels', []):
        idx, seconds = p.get('panel_index'), p.get('duration')
        if not isinstance(idx, int) or not isinstance(seconds, (int, float)) \
                or not _FALLS.search((skeletons.get(idx + 1) or {}).get('motion_intent') or ''):
            continue
        hit = next((float(end) for end, text in _BEAT.findall(p.get('motion_prompt') or '') if _IMPACT.search(text)), None)
        if hit is not None and seconds - hit > IMPACT_HOLD_SECONDS:
            issues.append(Issue(scene_id, idx, '', f"the hit lands by {hit:g}s and the clip holds {seconds - hit:g}s "
                                                   f"more, though panel {idx + 1} performs the fall: end within "
                                                   f"{IMPACT_HOLD_SECONDS}s of the hit and give panel {idx + 1} the time"))
    return issues


def visual_issues(p2: dict | None, p1a: dict | None, scene_id,
                  frames: dict[int, tuple[str | None, set[str]]] | None = None,
                  cars: dict[int, set[str]] | None = None, p1: dict | None = None) -> list[Issue]:
    """Pass 2: placeholder text left in a field; forbidden fluids in visual_start/visual_end; on a blocked panel, frame sides, millimetres, distances
    from the lens or a cam@ header (the block owns the frame's geometry); an ACTOR line for someone Pass 1A put out of frame or
    the computed BLOCKING says not to draw, or none for the person the blocking frames the shot on (`frames`:
    {panel: (subject, not drawn)}; WWIMF S1P3 described the Bride's face in a close-up computed on the Man, and the
    render followed the text; `cars`: {panel: occupants the VEHICLE BLOCKING does not draw}, whose over-the-shoulder
    partner and seat-camera framing Pass 2 copies whatever Pass 1A flagged); a prop the panel's action uses hidden out of frame at its start (the video model
    would have to invent it); an ECU on a face describing a body below the chin (the image pulls back to show it)."""
    states, frames, cars, riders = _by_index(p1a), frames or {}, cars or {}, seated(p1a, BELTED_SEATS)
    skeletons = _by_index(p1)
    # a blocked panel's framing is the camera's (frames, cars), not Pass 1A's flag
    out_of_frame = {i: {a['name'] for a in (p.get('state') or {}).get('actors', [])
                        if a.get('name') and a.get('in_frame') is False}
                    for i, p in states.items() if i not in frames and i not in cars}
    issues = []
    for p in (p2 or {}).get('panels', []):
        idx = p.get('panel_index')
        subject, undrawn = frames.get(idx, (None, cars.get(idx, set())))
        face = _face_ecu(skeletons.get(idx) or {}, states.get(idx) or {})
        for field in ('visual_start', 'visual_end', 'lights_and_camera'):
            text = p.get(field) or ''
            if words := _found(_STAND_IN, text):
                issues.append(Issue(scene_id, idx, '', f"{field} keeps placeholder text {words}: delete it, write only the shot"))
            if words := _found(_FLUIDS, text):
                issues.append(Issue(scene_id, idx, '', f"{field} shows unrenderable fluids {words}: use body mechanics"))
            if field != 'lights_and_camera':
                issues += twist_issues(text, riders.get(idx, set()), scene_id, idx, field)
            if face and field != 'lights_and_camera' and (words := _found(_BELOW_CHIN, _CHEST_TOKEN.sub('', text))):
                issues.append(Issue(scene_id, idx, '', f"{field} of an ECU on {face} describes {words}, below the "
                                                       "brow-to-chin frame: describe the face only"))
            if idx in frames and field != 'lights_and_camera' and (words := _found(_GEOMETRY, text)):
                issues.append(Issue(scene_id, idx, '', f"{field} writes camera geometry {words} the BLOCKING owns: "
                                                       "GEOMETRY-FREE FORMAT, look, expression and action only"))
            for name in sorted(out_of_frame.get(idx, set()) | undrawn):
                if _actor_line(name, text):
                    why = 'Pass 1A puts them out of frame' if name in out_of_frame.get(idx, ()) else \
                        'the BLOCKING camera does not frame them (do not draw this person)'
                    issues.append(Issue(scene_id, idx, name, f"{field} has an ACTOR line but {why}"))
        for name in unlisted({**(skeletons.get(idx) or {}), **(states.get(idx) or {}), **p}):
            issues.append(Issue(scene_id, idx, name, "visual_start has an ACTOR line but they are no actor of this panel: take "
                                                     "the line out, or make them an actor where this camera sees them"))
        skeleton = skeletons.get(idx) or {}
        intent, end = skeleton.get('motion_intent') or '', _THINGS.sub('', p.get('visual_end') or '')
        if _SHOT.search(intent) and not _DOWNED.search(intent) and (
                fall := _found(_FALLING, end) or sorted({*_LYING.findall(end)} - {*_LYING.findall(p.get('visual_start') or '')})):
            issues.append(Issue(scene_id, idx, '', f"visual_end has the one hit already falling or down {fall}: this clip ends with "
                                                   "the hit, them off balance but still on their feet; the next panel "
                                                   "performs the fall"))
        if skeleton.get('hook_type') != 'cold_open':  # a cold open may start mid-action
            issues += done_issues(skeleton.get('motion_intent') or '', p.get('visual_start') or '', scene_id, idx)
            before = states.get(idx - 1) if isinstance(idx, int) else None
            issues += aftermath_issues((states.get(idx) or {}).get('state') or {}, p.get('visual_start') or '', scene_id, idx,
                                       (before or {}).get('state'))
        if subject and (text := p.get('visual_start') or '') and not _actor_line(subject, text):
            issues.append(Issue(scene_id, idx, subject, f"visual_start has no ACTOR line for {subject}, whom the "
                                                        "BLOCKING frames this shot on: describe them, not someone else"))
        state = states.get(idx) or {}
        action = (state.get('motion_action') or '').lower()
        props = [n for x in (state.get('state') or {}).get('props', []) if (n := x.get('name'))]
        for line in re.findall(r'^PROP:[^\n]*', p.get('visual_start') or '', re.M):
            if _OUT_OF_FRAME.search(line) and (name := next((n for n in props if n in line), None)) \
                    and name.lower() in action:
                issues.append(Issue(scene_id, idx, name, f"visual_start hides {name} out of frame, but the panel's "
                                                         "action uses it: show it in frame from the first frame"))
    return issues


_FALLING = re.compile(rf'{_FALLS.pattern}|\bmid-(?:fall|collapse)\b|\b(?:falling|collapsing)\b', re.I)
_THINGS = re.compile(r'^[A-Z]{2,}:.*', re.M)  # PROP:, BG:, LIGHT:, CONTEXT: a casing falls too
_LYING = re.compile(r'^([\w-]+):\s*lying\b', re.M)
# an action that makes contact, and an end frame that stops short of one
_CONTACT = re.compile(r'\b(?:grabs?|seizes?|catch(?:es)?|grips?|hits?|strikes?|punch(?:es)?|kicks?|slaps?|stabs?|presses|touch(?:es)?|takes?|lands?'
                      r'|pushes)\b|\b(?:falls?|descends?|jumps?|leaps?|lunges?|drops?)\b[^,;.]*\b(?:onto|into|through)\b', re.I)
_SHORT_OF = re.compile(r'\bnot\s+(?:yet\s+)?(?:touch|contact|grip|reach|press|seiz|grab)\w*|\bshort\s+of\s+contact\b', re.I)


def contact_notes(p2: dict | None, p1a: dict | None, scene_id) -> list[Issue]:
    """Pass 2: an actor whose action makes a contact their visual_end line stops short of (prompts.CONTACT_MADE). A note:
    a third of them are another hand, or an action that only reaches."""
    states = _by_index(p1a)
    return [Issue(scene_id, p.get('panel_index'), a['name'], f"visual_end stops short of the contact the action makes: {short}")
            for p in (p2 or {}).get('panels', [])
            for a in ((states.get(p.get('panel_index')) or {}).get('state') or {}).get('actors') or []
            if a.get('name') and _CONTACT.search(a.get('motion_action') or '')
            and (short := _found(_SHORT_OF, _actor_line(a['name'], p.get('visual_end') or '')))]


# Artificial light sources a blackout or 'no streetlights' turns off, by kind: the words that name one lit
_LIGHT_KINDS = {
    'streetlights': r"street\s*-?\s*(?:lights?|lamps?)|sodium(?:-vapou?r)?|lamp-?posts?|street\s+lighting",
    'windows': r"lit windows?|window (?:light|glow)|lights? in (?:the )?windows?",
    'neon': r"neon",
}
_BLACKOUT = re.compile(r"\b(?:black-?out|power (?:cut|outage|failure)|grid (?:down|dead)|no (?:power|electricity))\b", re.I)
_DARK = r"(?:dark|off|out|extinguished|dead|unlit|switched off|gone)"
_NEGATED = re.compile(r"\b(?:no|without|unlit|dead|dark|darkened|extinguished|black(?:ed)?(?:-out)?|absent|zero)\W+(?:\w+\W+){0,3}$", re.I)


def dark_lights(active_lighting: str) -> list[str]:
    """The light kinds an episode's ACTIVE LIGHTING turns off: a blackout turns off all of them; 'no streetlights',
    'streetlights … completely dark' one kind."""
    if _BLACKOUT.search(active_lighting or ''):
        return list(_LIGHT_KINDS)
    off = []
    for kind, words in _LIGHT_KINDS.items():
        if re.search(rf"\b(?:no|without)\s+(?:\w+\s+){{0,2}}(?:{words})", active_lighting, re.I) or re.search(
                rf"(?:{words})\w*(?:\s+[\w-]+){{0,5}}?\s+(?:are|is|were|was|go|went|stay|remain)?\s*(?:completely\s+|all\s+|fully\s+)?{_DARK}\b",
                active_lighting, re.I):
            off.append(kind)
    return off


def light_issues(p2: dict | None, active_lighting: str, scene_id, changes: str = '') -> list[Issue]:
    """Pass 2: lighting_master, lights_and_camera or a visual lighting a source the episode's ACTIVE LIGHTING keeps
    dark (CRAB S3: 'inland sodium streetlight back-scatter' after the village blacked out in S1), unless the text
    itself says it is dark ('dead streetlights'), or the episode's own STATE CHANGES turn it off on screen (CRAB S1:
    the streetlights go out wave by wave; before that they burn)."""
    kinds = [k for k in dark_lights(active_lighting) if not re.search(rf"\b(?:{_LIGHT_KINDS[k]})", changes or '', re.I)
             and not (k != 'streetlights' and _BLACKOUT.search(changes or ''))]
    if _BLACKOUT.search(changes or ''):
        kinds = []
    if not kinds or not p2:
        return []
    fields = [(None, 'lighting_master', p2.get('lighting_master') or '')] + [
        (p.get('panel_index'), f, p.get(f) or '') for p in p2.get('panels', [])
        for f in ('lights_and_camera', 'visual_start', 'visual_end')]
    issues = []
    for idx, field, text in fields:
        for kind in kinds:
            lit = [m[0] for m in re.finditer(rf"\b(?:{_LIGHT_KINDS[kind]})\w*", text, re.I)
                   if not _NEGATED.search(text[:m.start()][-60:])
                   and not re.match(rf"\w*(?:\s+[\w-]+){{0,3}}?\s+(?:are|is|stand|stay|remain)?\s*{_DARK}\b", text[m.end():], re.I)]
            if lit:
                issues.append(Issue(scene_id, idx if idx is not None else 'scene', '',
                                    f"{field} lights {sorted(set(lit))}, but ACTIVE LIGHTING keeps them dark "
                                    f"({active_lighting[:120]}): light the frame only by sources that are on"))
    return issues


def motion_issues(p3: dict | None, scene_id, p1a: dict | None = None,
                  p1: dict | None = None, p2: dict | None = None) -> list[Issue]:
    """Pass 3: forbidden fluids and camera-relative directions in motion_prompt; a place the panel's action moves
    to or a posture it takes that motion_prompt never reaches; an ECU (Pass 1 scale) moving the body below the chin;
    voice over the TTS budget of the clip the video model makes; `speech_issues`;
    `duration_issues`; an actor who acts in motion_prompt but is in neither the start frame nor the end frame
    (`unseen_actor_issues`)."""
    states, skeletons, riders = _by_index(p1a), _by_index(p1), seated(p1a, BELTED_SEATS)
    scales = {i: _setup(p)[0] for i, p in skeletons.items()}
    ends = _by_index(p2)
    issues = []
    for p in (p3 or {}).get('panels', []):
        idx, motion = p.get('panel_index'), p.get('motion_prompt') or ''
        issues += twist_issues(motion, riders.get(idx, set()), scene_id, idx, 'motion_prompt')
        shot = {**skeletons.get(idx, {}), 'state': (states.get(idx) or {}).get('state')}
        if scales.get(idx) == 'ECU' and not (part_shot(shot) or insert_prop(shot)) and (
                words := sorted({*_found(_BELOW_CHIN, motion), *_found(_ECU_LEAN, motion), *_found(_BELOW_FRAME, motion)})):
            issues.append(Issue(scene_id, idx, '', f"ECU motion_prompt moves {words}, below the brow-to-chin frame: "
                                                   "move only the face and the head"))
        if scales.get(idx) == 'CU' and (words := _found(_BELOW_FRAME, motion)):
            issues.append(Issue(scene_id, idx, '', f"{scales[idx]} motion_prompt acts {words}, below the frame: the "
                                                   "video model pulls back to show it; keep the action inside the frame"))
        action = (states.get(idx) or {}).get('motion_action') or ''
        if (verbs := _found(_POSTURE, action)) and not _POSTURE_DONE.search(motion):
            issues.append(Issue(scene_id, idx, '', f"motion_action changes posture {verbs}, but motion_prompt never "
                                                   "performs it: perform the whole action within the clip"))
        for anchor in dict.fromkeys(a for a in _DESTINATION.findall(action) if a not in motion):
            issues.append(Issue(scene_id, idx, '', f"motion_prompt never reaches [{anchor}], where motion_action "
                                                   "moves: perform the whole action within the clip"))
        if words := _found(_FLUIDS, motion):
            issues.append(Issue(scene_id, idx, '', f"motion_prompt animates unrenderable fluids {words}"))
        if words := _found(_TO_CAMERA, motion):
            issues.append(Issue(scene_id, idx, '', f"motion_prompt uses camera-relative direction {words}: name a world target"))
        away = {a['name'] for a in ((states.get(idx) or {}).get('state') or {}).get('actors', [])
                if a.get('name') and a.get('in_frame') is False}
        issues += speech_issues(p, scene_id) + duration_issues(p, scene_id)
        if (p.get('duration') or 0) < video_max_seconds():
            issues += move_issues([{**p, 'state': (states.get(idx) or {}).get('state')}], scene_id)
        issues += unseen_actor_issues(away, motion, ends.get(idx) or {}, scene_id, idx)
        duration = p.get('duration')
        if isinstance(duration, (int, float)) and duration > 0:
            seconds = min(duration, video_max_seconds())  # the clip is cut to the model's length, speech with it
            chars = sum(len(text) for _, text in speaker_lines(p.get('dialogue'))) + len((p.get('voiceover') or '').strip())
            pauses = max(0, len(speaker_lines(p.get('dialogue'))) + bool((p.get('voiceover') or '').strip()) - 1)
            if chars > (budget := round(VOICE_CHARS_PER_SEC * (seconds - LINE_PAUSE * pauses))):
                extra = ' / '.join(f'«{s}»' for s in _unseeded(p, p1)) if p1 else ''
                issues.append(Issue(scene_id, idx, '', (OVER_VOICED if chars > _SEVERELY_OVER * budget else '') +
                                    f"dialogue + voiceover is {chars} chars, over the {budget:g}-char budget of a "
                                    f"{seconds:g}s clip{f' with {pauses} pause(s) between lines' if pauses else ''}: " + (f"cut what no dialogue_seed holds, {extra}; then " if extra else '') +
                                    "lengthen duration up to the clip's maximum, or give a line to the next panel; "
                                    "never squeeze the speech"))
    return issues


_MOUTHS = re.compile(r"\b(?:mouth|jaw|lips?)\b[^.;,]{0,25}?\b(?:opens?|drops?|parts?|moves?|forms?|slackens?)\b"
                     r"|\b(?:opens?|parts?|moves?)\s+(?:his|her|their|the)\s+(?:mouth|lips?|jaw)\b|\b(?:speaks|says|mouths|talks|answers|replies)\b", re.I)
_NODS = re.compile(r"\b(?:nods?|nodding|leans?\s+(?:in|toward|forward))\b", re.I)
_TIMED = re.compile(r"\[?(\d+(?:\.\d+)?)\s*s\]?\s*(?:→|->|–|-)\s*\[?(\d+(?:\.\d+)?)\s*s\]?\s*:")
_LOOSE_S = 0.7  # a line may start this much off its estimated second


def listener_issues(p3: dict | None, scene_id, people: set[str], person=lambda nick: nick) -> list[Issue]:
    """Someone opens the mouth while another's line is heard, or nods to a line from off-screen (prompts.LISTENER): the
    video model gives them that line. Each line's seconds are estimated in order (`speech_schedule`), so only a timed
    beat is held against them; an untimed one when they have no line at all."""
    issues = []
    for p in (p3 or {}).get('panels', []):
        lines = [(person(re.sub(r'\s*\([^)]*\)\s*$', '', head)) or head, off_screen_source(head) is not None, words)
                 for head, text in speaker_lines(p.get('dialogue')) if head and (words := delivery(text)[0])]
        if not lines:
            continue
        motion, seconds = clean_motion(p.get('motion_prompt') or ''), min(p.get('duration') or 0, video_max_seconds())
        times = speech_schedule([w for _, _, w in lines], seconds, VOICE_CHARS_PER_SEC, LINE_PAUSE)
        cuts = [*_TIMED.finditer(motion)]
        beats = [(float(m[1]), float(m[2]), motion[m.end():n.start() if n else None]) for m, n in zip(cuts, [*cuts[1:], None])] \
            or [(0.0, seconds, motion)]
        found = {}
        for start, end, text in beats:
            who = None
            for clause in re.split(r'(?<=[.;])\s+|\bCONCURRENT:', text):
                who = next((n for n in sorted(people, key=len, reverse=True)
                            if re.match(rf"\W*{re.escape(n)}(?![\w-])", clause.strip())), who)
                if not who:
                    continue
                own = any(n == who and a < end + _LOOSE_S and b > start - _LOOSE_S for (n, _, _), (a, b) in zip(lines, times))
                heard = [(n, off) for (n, off, _), (a, b) in zip(lines, times) if n != who and min(b, end) - max(a, start) > 0.2]
                if own or not heard:
                    continue
                if m := _MOUTHS.search(clause) or _NODS.search(clause) if any(off for _, off in heard) else _MOUTHS.search(clause):
                    found.setdefault(who, (m[0], heard[0][0], start, end))
        issues += [Issue(scene_id, p.get('panel_index'), who,
                         f"motion_prompt has {who} {act!r} at {a:g}–{b:g} s, while {speaker}'s line is heard: the video model "
                         f"would give {who} that line. {who} listens with lips closed: move eyes, breath, weight or hands")
                   for who, (act, speaker, a, b) in found.items()]
    return issues


_CRY = re.compile(r'\b(?:groan|moan|scream|sob(?!er)|wail|whimper|howl)\w*', re.I)


def sound_issues(p3: dict | None, scene: dict, scene_id) -> list[Issue]:
    """A cry the ACTION of the plan's P-block has while nothing in its Pass 3 panel sounds one. A scream with words is
    the line."""
    panels = sorted((p3 or {}).get('panels', []), key=lambda p: p.get('panel_index', 0))
    issues = []
    for p, block in zip(panels, panel_blocks(scene, len(panels))):
        action = ' '.join(_ACTION.findall(block)).strip()
        heard = ' '.join(p.get(k) or '' for k in ('sound_design', 'motion_prompt', 'dialogue', 'voiceover'))
        if (cry := _CRY.search(action)) and not _CRY.search(heard) \
                and not (cry[0].lower().startswith('scream') and p.get('dialogue')):
            issues.append(Issue(scene_id, p.get('panel_index'), '', f"nothing sounds the plan's '{cry[0]}' («{action}»): name it "
                                                                    "in sound_design, with who makes it and from where"))
    return issues


def foreign_line_issues(p3: dict | None, scene_id, own: str, others: str) -> list[Issue]:
    """Pass 3 dialogue that the plan gives another scene of the episode, not this one (Sevens S1P2: 'Drive around the
    block very slowly' at the curb, then again as the cab scene opened on it). own, others: scene_instructions."""
    mine = {x for _, line, _ in _seeds({'scene_instructions': own}) for x in sentences(line)}
    theirs = {x for _, line, _ in _seeds({'scene_instructions': others}) for x in sentences(line)} - mine
    issues = []
    for p in (p3 or {}).get('panels', []):
        for _, text in speaker_lines(p.get('dialogue')):
            if foreign := [x for x in sentences(text) if len(x.split()) >= 2 and x in theirs]:
                issues.append(Issue(scene_id, p.get('panel_index'), '', f"dialogue «{text}» is another scene's line "
                                                                        f"({'; '.join(foreign)}): speak only the "
                                                                        "lines this scene's DIALOGUE SEEDs give"))
    return issues


def voiceover_issues(p3: dict | None, scene_id, source: str) -> list[Issue]:
    """A Pass 3 voiceover that says nothing the source says, or rephrases an earlier one of the scene: Sevens.07 S1
    filled two silent panels with 'This is too easy.' / 'Too easy for sport.' before the plan's 'Too easy, no sport.'
    (prompts.VO_FROM_SOURCE). No source, no invention check."""
    known, earlier, issues = _plan_stems(source) if source.strip() else set(), [], []
    for p in (p3 or {}).get('panels', []):
        if not (line := (p.get('voiceover') or '').strip()):
            continue
        idx = p.get('panel_index')
        if known and invented_vo(line, known):
            issues.append(Issue(scene_id, idx, '', f"voiceover «{line}» says nothing the source says: voice the "
                                                   "source's thought or narration at this beat, in its words"))
        elif prior := restated_vo(line, earlier):
            issues.append(Issue(scene_id, idx, '', f"voiceover «{line}» restates the scene's earlier «{prior}»: voice "
                                                   "this panel's own beat from the source"))
        earlier.append(line)
    return issues


def unplanned_voice_notes(p3: dict | None, scene_spec: dict, scene_id) -> list[Issue]:
    """Pass 3 voiceovers sharing no word with the plan's block of their panel or a neighbour (the voice budget may move a
    line by one). A note: how many of them are made up is not known. No block per panel, nothing to compare."""
    panels = (p3 or {}).get('panels', [])
    blocks = panel_blocks(scene_spec, len(panels))
    return [Issue(scene_id, p.get('panel_index'), '', f"voiceover «{line}» is not in the plan of this panel or its neighbours")
            for i, p in enumerate(panels if blocks else ()) if (line := (p.get('voiceover') or '').strip())
            and invented_vo(line, _plan_stems(' '.join(blocks[max(0, i - 1):i + 2])))]


def motion_notes(p3: dict | None, scene_id, source: str = '') -> list[Issue]:
    """Pass 3 advisories, logged and never retried: millimetres in motion_prompt; with WARN_SPEECH=1 and a source,
    dialogue whose words the source mostly lacks (an adapted reply is allowed, so this is only a hint)."""
    speech = bool(source) and os.environ.get('WARN_SPEECH') == '1'
    issues = []
    for p in (p3 or {}).get('panels', []):
        idx = p.get('panel_index')
        if words := _found(_MILLIMETRES, p.get('motion_prompt') or ''):
            issues.append(Issue(scene_id, idx, '', f"motion_prompt measures in millimetres {words}: give face, breath "
                                                   "and finger actions a verb and no number"))
        for line in invented_lines(p.get('dialogue') or '', source) if speech else ():
            issues.append(Issue(scene_id, idx, '', f"dialogue line {line!r} is not in the source text"))
    return issues


_COMES_IN = r'(?:enters?|comes?\s+in|steps?\s+in|walks?\s+in|bursts?\s+in|runs?\s+in|appears?|emerges?)'


def unseen_actor_issues(away: set[str], motion: str, end: dict, scene_id, idx) -> list[Issue]:
    """An actor out of the start frame who acts in the clip must come into it: in the end frame (visual_end's ACTOR
    line) or entering in the motion itself ('Joshua enters through the door'). Otherwise the video model either invents
    a person or drops the action (Oldie 11.4: Bob shoulders aside a Frenki no frame holds)."""
    motion = clean_motion(motion)
    return [Issue(scene_id, idx, name, f"motion_prompt has {name} act, but {name} is in neither the start frame nor "
                                       "visual_end: perform the action with those in frame, or bring them in "
                                       f"('{name} enters through …'); a look toward them names a direction")
            for name in sorted(away)
            if acts_in(name, motion) and not in_end_frame(name, end)
            and not re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])\W+(?:\w+\W+){{0,2}}{_COMES_IN}\b", motion, re.I)]


def geometry(text: str) -> set[str]:
    return set(_found(_GEOMETRY, text))


def issues_block(issues: list[Issue]) -> str:
    return ('RULE VIOLATIONS found by the checker in your previous answer — fix every one and change nothing else:\n'
            + '\n'.join(f'- {i}' for i in issues))
