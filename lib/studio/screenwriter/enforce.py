"""Continuity enforcers: retry a pass once when the ledger, panel lint or placement finds issues; keep the better answer."""
import copy
import json
import logging
import re

from lib.core.utils import BRACKETED, orientation
from lib.studio.continuity import ledger
from lib.studio.geometry.blocking import annotation, panel_checks
from lib.studio.qa import panel_lint
from lib.studio.qa.plan_lint import panel_blocks
from lib.studio.bible.ref_names import ref_key
from lib.studio.geometry.blocking.room_blocking import _REACH_M, _intent
from lib.studio.geometry.blocking.blocking import below_frame_props, concealed_props, is_night, is_sunlit, scale_of
from lib.studio.geometry.positions.people_names import person_named
from lib.studio.geometry.positions.positions import distance_conflicts, off_seat
from lib.studio.geometry.positions.prop_holders import prop_holder
from lib.studio.geometry.positions.spatial_claims import _is_offstage, ungrounded
from lib.studio.refs.ref_errors import RefResolutionError
from lib.studio.refs.ref_resolver import validate_composite
from lib.studio.refs.variations import match_variation_target, panel_variation_requests, parse_variation
from lib.studio.geometry.rooms.room_models import animal_size_m
from lib.studio.geometry.vehicles.seats import SEATS
from lib.studio.screenwriter.cast import actor_name, name_people, person, resolve, seen_from, thing, unit
from lib.studio.screenwriter.fast_play import fast_play

logger = logging.getLogger(__name__)

_LOOK = re.compile(r'(?:\w+ declares )?wardrobe |rests at \[')  # Pass 1A's to fix, not 1B's


def _retry(result: dict | None, issues: list, block: str, rerun, patch: bool = True) -> dict | None:
    """rerun(block); with `patch` and every issue on a panel, only the panels from the first of them on, merged back.
    None when the call fails: the first answer stands. A spend limit (SystemExit) still stops the run."""
    def ask(text: str) -> dict | None:
        try:
            return rerun(text)
        except Exception as e:
            logger.warning(f"      ⚠️  Retry failed ({type(e).__name__}: {str(e)[:200]})")
            return None

    panels = (result or {}).get('panels') or []
    order = [p.get('panel_index') for p in panels]
    named = {getattr(i, 'panel_index', None) for i in issues}
    if not patch or not named <= set(order) or not (first := min(map(order.index, named))):
        return ask(block)
    asked = panels[first:]
    reply = ask(f"{block}\n\nRETURN ONLY PANELS {', '.join(map(str, order[first:]))}, each whole with its panel_index; "
                  f"the other panels stand. Your previous answer for them:\n{json.dumps(asked, ensure_ascii=False)}")
    got = {p.get('panel_index'): p for p in (reply or {}).get('panels') or []}
    return {**result, 'panels': panels[:first] + [got.get(p.get('panel_index'), p) for p in asked]} if got else None


_LOOK_JUMP = re.compile(r'wardrobe (\S+) → (\S+) (?:with no change|across a continuous cut)')


def _keep_looks(p1a: dict, issues: list) -> dict:
    """Pass 1A with each look that changed without a reason put back, from its panel until the look or the action
    changes again."""
    kept = copy.deepcopy(p1a)
    for issue in issues:
        if not (jump := _LOOK_JUMP.match(issue.message)):
            continue
        for panel in sorted(kept['panels'], key=lambda p: p.get('panel_index', 0)):
            actor = next((a for a in (panel.get('state') or {}).get('actors') or [] if a.get('name') == issue.character), None)
            if not actor or panel.get('panel_index', 0) < issue.panel_index:
                continue
            if actor.get('visual_ref') != jump[2]:
                break
            actor['visual_ref'] = jump[1]
            if ledger.end_look(panel, actor):
                break
    return kept


def _ledger_issues(p1a: dict | None, scene_spec: dict, prev_exit: dict | None, vehicles: set[str], lookup=None) -> list:
    panels = (p1a or {}).get('panels', [])
    issues = ledger.panel_issues(panels, scene_spec, lookup) + ledger.declared_issues(panels, scene_spec, lookup)
    if panels and (prev_exit or {}).get('panel'):
        first = min(panels, key=lambda p: p.get('panel_index', 0))
        issues += ledger.boundary_issues(prev_exit['panel'], prev_exit.get('scene'), first, scene_spec, vehicles, lookup)
        issues += ledger.return_issues(prev_exit.get('scene'), panels, scene_spec, lookup)
    return issues


def _enforce_ledger(p1a: dict | None, rerun, scene_spec: dict, prev_exit: dict | None, vehicles: set[str],
                    lookup=None) -> dict | None:
    """One corrective Pass 1A retry when the ledger finds unexplained changes; keeps the better answer, a look still
    changed without a reason put back (`_keep_looks`). `lookup` (ref name → JSON) measures places in metres."""
    def found(answer: dict | None) -> list:
        return _ledger_issues(answer, scene_spec, prev_exit, vehicles, lookup)

    if not (issues := found(p1a)):
        return p1a
    for issue in issues:
        logger.warning(f"      ⚠️  Continuity: {issue}")
    best = p1a if fast_play() else _ledger_retry(p1a, issues, rerun, found)
    left = found(best)
    if len(after := found(kept := _keep_looks(best, left))) < len(left):
        logger.info(f"      👕 Looks changed without a reason put back: {len(left)} → {len(after)} continuity issue(s)")
        return kept
    return best


def _ledger_retry(p1a: dict, issues: list, rerun, found) -> dict:
    """The corrective Pass 1A answer when it leaves fewer `found` issues, else the first."""
    retry = _retry(p1a, issues, ledger.issues_block(issues), rerun)
    left = found(retry) if retry else issues
    if retry and len(left) < len(issues) and len(retry.get('panels') or []) == len(p1a['panels']):
        logger.info(f"      🔁 Pass 1A retry: {len(issues)} → {len(left)} continuity issue(s)")
        return retry
    logger.warning(f"      ⚠️  Pass 1A retry did not reduce continuity issues ({len(issues)}); keeping the first answer")
    return p1a


def _enforce_lint(result: dict | None, rerun, lint, label: str, patch: bool = True, severe=None,
                  vital=None, minor=None) -> dict | None:
    """One corrective retry when panel_lint finds HARD-FAILURE rule violations; keeps the answer with fewer. `severe`
    marks the issues that outweigh any number of others and earn a second retry (Sevens S4: Pass 1 wrote 2 of the
    plan's 3 panels, the dropped one its 'Just for the moment' VO, and a retry with fewer other issues lost to it); a
    number instead of True weighs them against each other.
    `vital` marks the only issues `fast_play` retries; `minor` those that never buy one of the rest."""
    issues = lint(result)
    if not issues:
        return result
    for issue in issues:
        logger.warning(f"      ⚠️  {label}: {issue}")

    def rank(found: list) -> tuple[int, int, int]:
        return sum(map(severe, found)) if severe else 0, sum(not minor(i) for i in found) if minor else 0, len(found)

    if fast_play() and not (vital and any(map(vital, issues))):
        return result
    best, left = result, issues
    for _ in range(2 if rank(issues)[0] else 1):
        retry = _retry(best, left, panel_lint.issues_block(left), rerun, patch)
        if retry and rank(got := lint(retry)) < rank(left):
            logger.info(f"      🔁 {label} retry: {len(left)} → {len(got)} rule violation(s)")
            best, left = retry, got
        if not rank(left)[0]:
            break
    if rank(left)[0]:
        logger.error(f"      ❌ {label}: still {'; '.join(str(i) for i in left if severe(i))} after the retries")
    elif best is result:
        logger.warning(f"      ⚠️  {label} retry did not reduce rule violations ({len(issues)}); keeping the first answer")
    return best


def canonical_refs(p1a: dict | None, refs: dict, places: list[str] = ()) -> dict | None:
    """Each actor's visual_ref (or, when empty, name) rewritten to the ref it spells: renders find refs by
    exact name, so 'Kennō', 'Bodyguard-2' or the text's 'Кэнно' would silently lose the 'Kenno' / 'Bodyguard' card.
    A person's name (in actors, must_show and must_hide) becomes their base ref: the ledger and blocking key people by name, so 'Рэйден' in one panel
    and 'Toryumon-Reyden' in the next would be two people. Extras keep their names. A vehicle prop the panel is not
    set in (its state.place, else the scene's location: `places[0]`) is its Exterior (`cast.seen_from`); the other
    places of its environment do not count (Dahl: an area of the driveway and 'Cadillac' drew the car's interior)."""
    for panel in (p1a or {}).get('panels', []):
        for actor in panel.get('state', {}).get('actors', []):
            if (actor.get('visual_ref') or '').lower() == 'none':
                actor['visual_ref'] = ''
            actor['visual_ref'] = resolve(actor.get('visual_ref') or actor.get('name', ''), refs) \
                or actor.get('visual_ref', '')
            actor['name'] = actor_name(actor.get('name', ''), refs)
            if actor.get('gaze_target'):
                actor['gaze_target'] = name_people(actor['gaze_target'], refs)
        taken = set()  # two of one name are two people: the later ones numbered, or each overwrites the other's spot
        for actor in panel.get('state', {}).get('actors', []):
            name, i = actor['name'], 1
            while actor['name'] in taken:
                i += 1
                actor['name'] = f'{name}-{i}'
            taken.add(actor['name'])
        here = [(panel.get('state') or {}).get('place') or next(iter(places), '')]
        for prop in panel.get('state', {}).get('props', []):
            name = prop.get('name', '')
            prop['name'] = thing(name, refs) or seen_from(name, refs, here) or name
        for key in ('must_show', 'must_hide'):
            if key in panel.get('state', {}):
                panel['state'][key] = [actor_name(n, refs) for n in panel['state'][key]]
    return p1a


def fill_places(p1a: dict | None, scene_spec: dict) -> None:
    """Each Pass 1A panel's state.place as one of the scene's places, spelled as listed (a view suffix or case
    dropped); a single-place scene's, or an empty one, is its location. An unknown place ('Canyon and Boulders') is
    the one the plan's block names, else kept for the lint."""
    places = ledger.scene_places(scene_spec)
    own = {ref_key(ledger.area_of(p)): p for p in places}
    panels = (p1a or {}).get('panels', [])
    planned = [ledger.BEAT_PLACE.match(b) for b in panel_blocks(scene_spec, len(panels))] or [None] * len(panels)
    for panel, tag in zip(panels, planned):
        state = panel.setdefault('state', {})
        said = state.get('place') or ''
        state['place'] = (scene_spec.get('location') or '') if len(places) < 2 or not said \
            else own.get(ref_key(ledger.area_of(said))) or own.get(ref_key(ledger.area_of(tag[1] if tag else '')), said)


def drop_elsewhere(p1a: dict | None, scene_spec: dict, anchors: dict[str, set[str]]) -> None:
    """In a cross-cut or an area, who is out of frame and at an [anchor] of another of the scene's places, or shown
    only there ('behind Ned'), is no actor of the panel: the roster is its place's people, and blocking would look
    for them there."""
    if ledger.environment_kind(scene_spec) not in ('area', 'crosscut'):
        return
    own, shown = {ledger.area_of(p) for p in ledger.scene_places(scene_spec)}, {}
    states = [panel.get('state') or {} for panel in (p1a or {}).get('panels', [])]
    for state in states:
        for a in state.get('actors') or []:
            if a.get('in_frame') is not False:
                shown.setdefault(a.get('name'), set()).add(ledger.area_of(state.get('place') or ''))
    for state in states:
        if (here := ledger.area_of(state.get('place') or '')) not in own:
            continue
        there = set().union(*(anchors.get(p, set()) for p in own - {here})) - anchors.get(here, set())
        state['actors'] = [a for a in state.get('actors') or [] if a.get('in_frame') is not False
                           or here in shown.get(a.get('name'), {here})
                           and (not (at := set(BRACKETED.findall(a.get('position') or ''))) or at - there)]


def unknown_ref_issues(p1a: dict | None, refs: dict) -> list[str]:
    """visual_refs naming no ref (after canonical_refs); '' is an extra without a ref and passes."""
    panels: dict[str, list] = {}
    for panel in (p1a or {}).get('panels', []):
        for actor in panel.get('state', {}).get('actors', []):
            if (v := actor.get('visual_ref')) and v not in refs:
                panels.setdefault(v, []).append(panel.get('panel_index'))
    return [f"visual_ref '{v}' (panels {', '.join(map(str, idx))}) names no ref: use a person's ref_name or variation from REFS "
            f"exactly as written, or '' for an extra who has no ref" for v, idx in panels.items()]


def canonical_contract(scene_spec: dict, refs: dict) -> None:
    """The scene contract's visual_refs rewritten like canonical_refs, so the ledger compares like with like."""
    for key in ('entry_state', 'exit_state'):
        for item in scene_spec.get(key) or []:
            item['visual_ref'] = resolve(item.get('visual_ref', ''), refs) or item.get('visual_ref', '')
            item['character'] = person(item.get('character', ''), refs) or item.get('character', '')


def carry_looks(scene_spec: dict, prev_exit: dict | None) -> None:
    """A continuous scene's entry_state wears what the previous scene's panels left on each person, not what the plan
    guessed before they were written (Unforgiven S1: P11 freed Davey, the plan's states kept him pinned into S2 and he
    broke free twice more); so does an exit_state that only repeats the guess."""
    if scene_spec.get('transition_in', 'continuous') != 'continuous':
        return
    panels = ((prev_exit or {}).get('scene') or {}).get('panels') or []
    worn = {a['name']: ledger.end_look(p, a) or a['visual_ref'] for p in sorted(panels, key=lambda p: p.get('panel_index', 0))
            for a in (p.get('state') or {}).get('actors') or [] if a.get('name') and a.get('visual_ref')}
    guessed = {i.get('character'): i['visual_ref'] for i in scene_spec.get('entry_state') or [] if i.get('visual_ref')}
    for name, look in guessed.items():
        if (now := worn.get(name, look)) != look:
            logger.info(f"      👕 {name} enters as {now}, as the previous scene left them, not {look}")
            for item in (*scene_spec['entry_state'], *(scene_spec.get('exit_state') or [])):
                if item.get('character') == name and item.get('visual_ref') == look:
                    item['visual_ref'] = now


def canonical_focus(p1: dict | None, refs: dict) -> None:
    """Pass 1 focus targets as ref names ('Невеста' → 'Bride'): blocking finds a shot's subject by actor name."""
    for panel in (p1 or {}).get('panels', []):
        focus = (panel.get('drama_requirements') or {}).get('focus_priority')
        if not isinstance(focus, dict):
            continue
        for key in ('primary_target', 'secondary_target'):
            if name := focus.get(key):
                focus[key] = person(name, refs) or thing(name, refs) or name


def frame_focus_holders(p1: dict | None, p1a: dict | None) -> None:
    """Whoever holds a prop the shot focuses on is in frame: left out, Pass 2 floats the prop with an off-frame hand."""
    focus = {p.get('panel_index'): (p.get('drama_requirements') or {}).get('focus_priority')
             for p in (p1 or {}).get('panels', [])}
    for panel in (p1a or {}).get('panels', []):
        targets = focus.get(panel.get('panel_index'))
        state = panel.get('state') or {}
        for target in (targets.get('primary_target'), targets.get('secondary_target')) if isinstance(targets, dict) else ():
            holder = next((a for a in state.get('actors') or [] if a.get('name') == prop_holder(state, target or '')), None)
            if holder and holder.get('in_frame') is False:
                holder['in_frame'] = True
                logger.info(f"      🤲 Panel {panel.get('panel_index')}: {holder['name']} holds {target} — in frame")


def show_focus(p1: dict | None, p1a: dict | None) -> None:
    """The person a shot focuses on is not in its must_hide: with its subject hidden a shot has no camera. Someone who
    walks out of sight during the panel is seen as it opens."""
    focus = {p.get('panel_index'): (p.get('drama_requirements') or {}).get('focus_priority')
             for p in (p1 or {}).get('panels', [])}
    for panel in (p1a or {}).get('panels', []):
        targets, state = focus.get(panel.get('panel_index')), panel.get('state') or {}
        who = targets.get('primary_target') if isinstance(targets, dict) else targets
        if who and who in (state.get('must_hide') or []):
            state['must_hide'] = [n for n in state['must_hide'] if n != who]
            logger.info(f"      👁  Panel {panel.get('panel_index')}: {who} is the focus — not in must_hide")


def panel_extras(panel: dict, refs: dict) -> tuple[dict, list[str]]:
    """The panel's usable location_variations (by place: `positions` may turn its view) and composite, in ref names;
    and why each other one is not: the render would stop on it."""
    extras, problems, states = {}, [], {}
    here = panel.get('location_references') or []
    raw = panel.get('location_variations') or []
    for entry in raw if isinstance(raw, list) else [raw]:
        try:
            for request in panel_variation_requests({'location_variations': [entry]}):
                views = match_variation_target(request.target, here) \
                    or match_variation_target(resolve(request.target, refs) or '', here)
                if not views:
                    problems.append(f"location_variations names {request.target!r}, no place of this panel ({here})")
                elif states.setdefault(place := ledger.area_of(views[0]), request.spec.key) != request.spec.key:
                    problems.append(f"location_variations shows {place} as {states[place]!r} and {request.spec.key!r}")
        except RefResolutionError as e:
            problems.append(f"location_variations: {e}")
    if states:
        extras['location_variations'] = [{'place': p, 'variation': key} for p, key in states.items()]
    if comp := panel.get('composite'):
        try:
            if isinstance(comp, dict) and isinstance(inner := comp.get('inner_ref'), str):
                comp = {**comp, 'inner_ref': resolve(inner, refs) or inner}
            comp = validate_composite({**panel, 'composite': comp})
            if comp['inner_ref'] in refs:
                extras['composite'] = comp
            else:
                problems.append(f"composite inner_ref {comp['inner_ref']!r} is no reference")
        except RefResolutionError as e:
            problems.append(f"composite: {e}")
    return extras, problems


def extras_issues(p2: dict | None, p1b: dict | None, refs: dict, scene_id) -> list:
    """Pass 2's unusable panel_extras, judged in the views Pass 1B's camera computed."""
    views = {p.get('panel_index'): p.get('location_references') for p in (p1b or {}).get('panels', [])}
    return [ledger.Issue(scene_id, p.get('panel_index'), '', problem) for p in (p2 or {}).get('panels', [])
            for problem in panel_extras({**p, 'location_references': views.get(p.get('panel_index'))
                                         or p.get('location_references')}, refs)[1]]


_LAMPLIT = re.compile(r'\b(?:flood ?lights?|street ?(?:lights?|lamps?)|neon|lamplight|lamplit)\b', re.I)


def dark_time(light: str, daytime: str = '') -> str:
    """'night' or 'evening' when the sun is off a panel, else '': its light says so, or it names no sunlight and the
    episode's daytime is evening or night (one that only ends there, 'afternoon to evening', under lamps)."""
    if is_night(light):
        return 'night'
    late = re.search(r'\b(night|evening)\b', daytime, re.I)
    if not late or is_sunlit(light):
        return ''
    ranges = re.search(r'\b(?:morning|noon|midday|afternoon)\b', daytime, re.I)
    return late[1].lower() if not ranges or _LAMPLIT.search(light) else ''


def night_plates(panel: dict, light: str, refs: dict, daytime: str = '') -> list[dict]:
    """The panel's location_variations, with `night` or `evening` (dark_time) for each outdoor place a dark panel
    shows whose truth view is sunlit: the image model copies the reference's daylight over the lighting text
    (Sevens.07 S3)."""
    states = {v['place']: v['variation'] for v in panel.get('location_variations') or []}
    if time := dark_time(f"{light} {panel.get('lights_and_camera') or ''}", daytime):
        for place in dict.fromkeys(map(ledger.area_of, panel.get('location_references') or [])):
            plate = refs.get(f'{place}-View-Primary') or {}
            state = states.get(place, '')
            if plate.get('type') == 'Outdoor' and is_sunlit(plate.get('visual_desc') or '') \
                    and not (state and 'time' in parse_variation(state).axes):
                states[place] = parse_variation(f'{state}+{time}').key
    return [{'place': p, 'variation': v} for p, v in states.items()]


def canonical_panel_refs(merged: dict, refs: dict, daytime: str = '') -> None:
    """Each panel's references rewritten to ref names (a bible name or alias too: a place's gives its truth view);
    names of props without a ref are kept. Every in-frame actor's visual_ref is in them and no other look of theirs
    (the end frame's would be drawn too); a prop is referenced in the state it is in, one the action of an MS or WS names too; one resting below a
    close shot's bottom edge or hidden in something is not (blocking.below_frame_props, concealed_props). A vehicle the panel is not in (`ledger.panel_place`) is referenced by its Exterior
    (`cast.seen_from`)."""
    for panel in merged.get('panels', []):
        here = [ledger.panel_place(panel, merged)]
        panel['references'] = list(dict.fromkeys(seen_from(n, refs, here) or n for n in panel.get('references') or []))
        panel['location_references'] = list(dict.fromkeys(resolve(n, refs) or n
                                                          for n in panel.get('location_references') or []))
        props = {p.get('name') for p in panel.get('state', {}).get('props') or []}
        states = {base: n for n in props if n in refs and (base := refs[n].get('character_ref')) and base not in props}
        panel['references'] = [states.get(r, r) for r in panel['references']]  # Sevens.07 S4: the covered corpse, bare
        framed = [v for a in panel.get('state', {}).get('actors', []) if a.get('in_frame') and (v := a.get('visual_ref')) in refs]
        low = {*below_frame_props(panel), *concealed_props(panel)}
        looks = {unit(v, refs[v]): v for v in framed}
        handled = [n for n in props if scale_of(panel) in ('WS', 'MS') and refs.get(n, {}).get('type') == 'Object'
                   and ledger._named(n, panel.get('motion_action') or '')]
        panel['references'] = [r for r in dict.fromkeys([*panel['references'], *framed, *sorted(handled)]) if r not in low
                               and looks.get(unit(r, refs[r]) if r in refs else None, r) == r]
        extras, problems = panel_extras(panel, refs)
        for problem in problems:
            logger.warning(f"      ⚠️  Panel {panel.get('panel_index')}: dropped, {problem}")
        for key in ('location_variations', 'composite'):
            panel.pop(key, None)
        panel.update(extras)
        if states := night_plates(panel, merged.get('lighting_master') or '', refs, daytime):
            panel['location_variations'] = states
        inner = extras.get('composite', {}).get('inner_ref')  # listed too, it would be drawn as a thing of the place
        panel['references'] = [r for r in panel['references'] if r != inner or r in framed]


def distance_issues(p1a: dict | None, scene: dict, lookup) -> list:
    """distance_conflicts of each Pass 1A panel, in the anchors of its place; one repeated panel after panel once."""
    found = {}
    for p in (p1a or {}).get('panels', []):
        for conflict in distance_conflicts(p, ledger.location_anchors(ledger.panel_place(p, scene), lookup)):
            found.setdefault(conflict, p.get('panel_index'))
    return [ledger.Issue(scene.get('scene_local_id'), index, *conflict) for conflict, index in found.items()]


def run_issues(p1a: dict | None, scene: dict, lookup) -> list:
    """Pass 1A: whoever runs, on foot, farther than their clip lasts (Unforgiven S5P2: 65 m in 6 s)."""
    issues = []
    for p in (p1a or {}).get('panels', []):
        anchors = ledger.location_anchors(ledger.panel_place(p, scene), lookup)
        at = ledger.places(p, scene, lambda _: anchors) if anchors and p.get('duration') else {}
        for a in (p.get('state') or {}).get('actors') or []:
            spot = at.get(name := a.get('name'))
            if not spot or spot.seat or animal_size_m(name) or 'saddle' in (a.get('position') or ''):
                continue
            if run := panel_checks.too_far(a.get('motion_action'), ledger._anchor_xy(anchors, spot.anchor), anchors, p['duration']):
                issues.append(ledger.Issue(scene.get('scene_local_id'), p.get('panel_index'), name, (
                    f"runs {run[1]:.0f} m to [{run[0]}] in {p['duration']} s, {panel_checks._RUN_MPS * p['duration']:.0f} m at most: "
                    "write only what the clip shows ('breaks into a run out onto the open floor', no far anchor named), or "
                    f"start them on the way, 'N m in front of [{run[0]}]'")))
    return issues


_BESIDE_M = 1.8  # of 60 saved close-ups the camera held four in five of those nearer, half of those at 2 m


def show_issues(p1a: dict | None, p1: dict | None, scene: dict, lookup, aspect: str = '9:16') -> list:
    """Pass 1A: a must_show person a CU this far from its focus, or an ECU (in a landscape frame, past arm's reach), cannot
    hold (an over-the-shoulder partner is its foreground); in an MS or wider, someone the panel's motion_action leads a
    clause with, whom the camera is not built on."""
    shots, issues = {p.get('panel_index'): p for p in (p1 or {}).get('panels', [])}, []
    reach = _REACH_M if orientation(aspect) == 'landscape' else 0  # an ECU's; a portrait one holds its focus alone
    for p in (p1a or {}).get('panels', []):
        drama = (shot := shots.get(p.get('panel_index')) or {}).get('drama_requirements') or {}
        if (scale := scale_of(shot)) == 'MCU' or drama.get('composition_style') == 'Over-the-shoulder':
            continue
        anchors = ledger.location_anchors(ledger.panel_place(p, scene), lookup)
        at = ledger.places(p, scene, lambda _: anchors)
        if scale in ('MS', 'WS'):
            aimed = frozenset().union(*_intent({**shot, **p}))
            issues += [ledger.Issue(scene.get('scene_local_id'), p.get('panel_index'), name, (
                "acts in the panel's motion_action, but is neither its focus nor in must_show, so the camera may leave them out: "
                "add them to must_show, or keep what they do to their own motion_action"))
                for a in (p.get('state') or {}).get('actors') or [] if (name := a.get('name')) and name not in aimed and anchors
                and not at[name].seat and not _is_offstage(a, anchors)  # who comes in from outside is in no frame yet
                and re.search(rf"(?:^|[;.])\s*(?:[\w-]+(?:, and |, | and ))*{re.escape(name)}(?!['’\w-])", p.get('motion_action') or '')]
            continue
        focus = drama.get('focus_priority') or {}
        if not isinstance(focus, dict) or not (who := person_named(str(focus.get('primary_target') or ''), list(at))):
            continue
        for name in (p.get('state') or {}).get('must_show') or []:
            if name == who or name not in at:
                continue
            away = ledger._apart(at[who], at[name], anchors)
            if not (held := reach if scale == 'ECU' else _BESIDE_M) or away and away > held:
                issues.append(ledger.Issue(scene.get('scene_local_id'), p.get('panel_index'), name, (
                    f"is in must_show of a {scale} on {who}" + (f', {away:.0f} m away' if away else '') +
                    ': the frame cannot hold both; drop them from must_show, their reaction is the next panel')))
    return issues


def _apply_placements(p1a: dict | None, p1b: dict | None, refs: dict) -> None:
    """Pass 1B placements onto Pass 1A actors, matched by name as canonical_refs wrote it."""
    placements = {p.get('panel_index'): {actor_name(pl.get('character') or '', refs): pl
                                         for pl in p.get('placements') or []}
                  for p in (p1b or {}).get('panels', [])}
    for panel in (p1a or {}).get('panels', []):
        for actor in panel.get('state', {}).get('actors', []):
            pl = placements.get(panel.get('panel_index'), {}).get(actor.get('name'))
            actor.pop('placement', None)
            # a rider's seat is their place: a street anchor beside it (Sevens.07 S1: Frelaine in the cab 'at'
            # zone-curb-table) only misleads the ledger and the prompts
            if pl and actor.get('vehicle_position') not in SEATS:
                actor['placement'] = {k: pl[k] for k in SPOT if k in pl}


def _position_issues(p1a: dict | None, p1b: dict | None, scene_spec: dict, character_info: dict, aspect: str,
                     prev_exit: dict | None = None, p1: dict | None = None) -> list:
    """Camera conflicts (panel_checks.conflicts), shots to take again (panel_checks.RETAKE), a camera standing where the
    action moves (panel_lint.lens_issues), placements that resolve to nothing or leave their Pass 1A anchors, a fall
    placed lying, unexplained moves, and breaks with the scene contract or the previous scene, in metres."""
    _apply_placements(p1a, p1b, character_info)
    shots, cams = ({p.get('panel_index'): p for p in (r or {}).get('panels', [])} for r in (p1, p1b))
    # a copy: annotate's out-of-frame flags on Pass 1A's own actors reached Pass 2 and the refs, and the final annotate
    # restored them (WWIMF S2P7/P9: Pass 2 wrote the Man's ECU, refs ['Man'], blocking and render framed Evelin)
    scene = {'scene_local_id': scene_spec.get('scene_local_id'), 'location': scene_spec.get('location', ''),
             'environment': scene_spec.get('environment'), 'panels': [
                 {**copy.deepcopy({**shots.get(i, {}), **p}), **cams.get(i, {})}
                 for p in (p1a or {}).get('panels', []) for i in [p.get('panel_index')]]}
    stats = annotation.annotate([scene], character_info.get, aspect)
    rooms = [(p, ledger.location_anchors(ledger.panel_place(p, scene), character_info.get)
              or ledger.location_anchors(scene['location'], character_info.get)) for p in scene['panels']]
    issues = [ledger.Issue(*c) for c in stats['conflicts']] + panel_lint.lens_issues(scene['panels'],
                                                                                    scene['scene_local_id'])
    issues += [ledger.Issue(s, p, '', note) for s, p, note in stats['notes'] if panel_checks.RETAKE.search(note)]
    issues += [ledger.Issue(scene['scene_local_id'], p.get('panel_index'), a.get('name'),
                           f"placement {a['placement'].get('anchor') or a['placement'].get('target')!r} matches no "
                           'ROOM ANCHOR id and no actor placed on one')
              for p, anchors in rooms if anchors
              for actors in [p.get('state', {}).get('actors', [])]
              for loose in [ungrounded({x['name']: x['placement'] for x in actors if x.get('placement')}, anchors)]
              for riding in [{x.get('name') for x in actors if x.get('vehicle_position') in SEATS}]
              for a in actors if a.get('in_frame') and a.get('name') in loose
              and not {a.get('name'), a['placement'].get('target')} & riding
              and not (a.get('pos') or {}).get('past_window')]
    issues += [ledger.Issue(scene['scene_local_id'], p.get('panel_index'), a.get('name'),
                            f"placement [{anchor}] is not where Pass 1A puts them: {a['position']!r}")
               for p, anchors in rooms
               for a in p.get('state', {}).get('actors', [])
               if (anchor := (a.get('placement') or {}).get('anchor'))
               and (named := ledger.spots_named(a.get('position'), anchors))
               and not any(ledger.same_spot(n, ledger.Place('', None, anchor, ''), anchors) for n in named)]

    issues += [ledger.Issue(scene['scene_local_id'], p.get('panel_index'), a.get('name'),
                            f"sits on the ground (sits_on), but the placement seats them on [{seat}]: `against-wall` or `beside` it")
               for p, anchors in rooms if anchors
               for a in p.get('state', {}).get('actors', []) if (seat := off_seat(a, anchors))]

    def posture(actor: dict) -> str | None:
        return (actor.get('pos') or actor.get('placement') or {}).get('posture')

    issues += panel_lint.unshown_issues(scene['panels'], scene_spec, scene['scene_local_id'])
    issues += panel_lint.down_issues(scene['panels'], scene['scene_local_id'], posture)
    issues += panel_lint.posture_issues(scene['panels'], scene['scene_local_id'], posture)
    found = ledger.panel_issues(scene['panels'], scene, character_info.get) + \
        ledger.declared_issues(scene['panels'], scene_spec, character_info.get)
    if scene['panels'] and (prev_exit or {}).get('panel'):
        first = min(scene['panels'], key=lambda p: p.get('panel_index', 0))
        found += ledger.boundary_issues(prev_exit['panel'], prev_exit.get('scene'), first, scene_spec, lookup=character_info.get)
        found += ledger.return_issues(prev_exit.get('scene'), scene['panels'], scene_spec, character_info.get)
    return list(dict.fromkeys(issues + [i for i in found if not _LOOK.match(i.message)]))  # once each


def _enforce_positions(p1a: dict | None, p1b: dict | None, rerun, scene_spec: dict, character_info: dict,
                       aspect: str, prev_exit: dict | None = None, p1: dict | None = None) -> dict | None:
    """Corrective Pass 1B retries (_enforce_lint; Pass 1B owns placements and the requested view) for _position_issues: a
    focus or must_show person no camera frames outweighs the rest; a shot to take again (RETAKE) weighs least."""
    if not p1b:
        return p1b

    def lint(answer):
        return _position_issues(p1a, answer, scene_spec, character_info, aspect, prev_exit, p1)

    kept = _enforce_lint(p1b, rerun, lint, 'Pass 1B', severe=lambda issue: panel_checks.NO_CAMERA in issue.message,
                         vital=lambda issue: panel_checks.UNFRAMED_FOCUS in issue.message,
                         minor=lambda issue: panel_checks.RETAKE.search(issue.message))
    if not (kept_left := lint(kept)):
        return kept
    if carried := _carry_over(kept, kept_left, prev_exit, character_info,
                              {p.get('panel_index'): ledger.area_of(ledger.panel_place(p, scene_spec))
                               for p in (p1a or {}).get('panels', [])}):
        after = lint(carried)
        if len(after) < len(kept_left):
            logger.info(f"      📌 Kept where the previous scene left them: {len(kept_left)} → {len(after)} issue(s)")
            return carried
    lint(kept)  # re-apply the kept answer's placements
    return kept


_CUT_MOVE = re.compile(r'^moves .* across a continuous cut$')


def _carry_over(p1b: dict, issues: list, prev_exit: dict | None, refs: dict,
                place_of: dict | None = None) -> dict | None:
    """Pass 1B with each actor who still moves across a continuous cut put back on the previous scene's last
    placement, in the first panel and every following panel that keeps that first placement (WWIMF S2P1: the Groom
    and Evelin slid 1.1 m toward the Bride through two Pass 1B answers), while they stay in the place the previous
    scene left them in (place_of: panel index → place). None when nothing is carried."""
    prev_scene, prev_last = (prev_exit or {}).get('scene') or {}, (prev_exit or {}).get('panel')
    earlier = prev_scene.get('panels') or [prev_last] if prev_last else []
    movers = {i.character for i in issues if _CUT_MOVE.match(i.message)}
    before = {}  # where the last panel each was in left them: a crosscut may have ended in the other place
    for p in sorted(earlier, key=lambda p: p.get('panel_index', 0)):
        there = ledger.area_of(ledger.panel_place(p, prev_scene))
        before |= {a.get('name'): (a['placement'], there) for a in (p.get('state') or {}).get('actors') or []
                   if a.get('name') in movers and a.get('placement')}
    if not before:
        return None
    carried = copy.deepcopy(p1b)
    for name, (was, there) in before.items():
        first = None
        for panel in sorted(carried.get('panels') or [], key=lambda p: p.get('panel_index', 0)):
            pl = next((pl for pl in panel.get('placements') or []
                       if (person(pl.get('character') or '', refs) or pl.get('character')) == name), None)
            if pl is None and first is None:
                continue
            spot = pl and {k: pl.get(k) for k in SPOT}
            if pl is None or first not in (None, spot) or (place_of or {}).get(panel.get('panel_index'), there) != there:
                break
            first = spot
            pl.update({k: was.get(k, pl.get(k)) for k in SPOT})
    return carried


SPOT = ('anchor', 'relation', 'target', 'distance_m', 'height_m', 'posture')
