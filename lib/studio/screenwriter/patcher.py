"""Patches for a finished screenplay: the text model proposes small edits for what the checks find, and code keeps those
that solve a problem without a new one (`positions` only reports them, fast play only logs them)."""
import copy
import json
import logging
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from typing import NamedTuple

from lib.core.prompts import JUST_BEFORE, NEAR_SIDE, POSTURES, SITS_ON
from lib.core.schemas import PANEL_PATCH_SCHEMA, PATCH_TEXTS
from lib.llm.base import BaseLLM
from lib.studio.continuity import ledger
from lib.studio.geometry.blocking.annotation import annotate
from lib.studio.qa import panel_lint
from lib.studio.screenwriter.enforce import SPOT

logger = logging.getLogger(__name__)

TRIES = 2  # the model's answers per scene: the second is told why its patches were refused
_NUMBER = re.compile(r'\d+(?:\.\d+)?')
_SPOKEN = re.compile(r'“[^”]*”')
_SHOWN = ('panel_index', 'scale', 'duration', 'camera_position', 'camera_side', 'camera_anchor', 'location_references',
          'visual_disposition', 'motion_action', 'dialogue')
_ACTOR = ('name', 'in_frame', 'position', 'placement', 'pose', 'sits_on', 'head_direction', 'chest_direction', 'gaze_target',
          'motion_action', 'end_posture', 'frame_facing', 'pos')

ASK = f"""You fix the staging of a finished screenplay scene. PROBLEMS lists what the code found once it placed everyone and
computed each camera. Write the smallest patches that solve them; leave alone what no problem names.

- One patch solves one problem, with every edit it needs: when someone stands elsewhere, the panels after it that keep
  them there too, and each text that says where they are or which way they face.
- `placements` moves a person: `position` is the sentence, the other fields the same spot for the code. Anchor ids only
  from ANCHORS. Keep the posture unless it is the problem.
- `edits` changes a text. In {', '.join(f'`{f}`' for f in PATCH_TEXTS)}, `old` is a snippet that occurs there exactly
  once and `new` replaces it; in any other field `new` is the whole new value and `old` is empty.
- `camera_position`, `camera_side` and `camera_anchor` ask for a view and agree with each other. Code computes the lens
  and the coordinates: never write them.
- `must_show` lists, comma-separated, everyone the camera must hold besides the focus.
- When a text and the computed camera disagree on whose face or back is seen, correct the text, unless the story needs
  that side: then ask for the camera.
- Never change what is said, who is in the panel, what happens in the story, or drop anyone from the frame. A clip may
  only get longer.
- A problem no such edit solves gets no patch.
- Every patch is computed again: one that solves nothing or adds a problem is refused.

{JUST_BEFORE}

{NEAR_SIDE}

Metres: x from image-left to image-right seen from the entrance, y from the entrance to the far wall. `pos`, `camera_m`,
`frame_facing` and `visual_disposition` are computed, for you to read."""


class Solved(NamedTuple):
    scene: dict  # as annotate leaves it
    issues: list[ledger.Issue]
    people: set[tuple]  # (panel_index, name, 'in frame' | 'placed'): someone unplaced has no problem to find


def solve(story: list[dict], i: int, lookup, aspect: str, cast: dict | None = None) -> Solved:
    """Scene `i` placed and filmed, on a copy: what positions reports, the clip lengths, and the story's continuity."""
    story = copy.deepcopy(story)
    scene = story[i]
    stats = annotate([scene], lookup, aspect, cast, story)
    sid, panels = scene.get('scene_id'), scene.get('panels', [])

    def posture(actor: dict) -> str | None:
        return (actor.get('pos') or actor.get('placement') or {}).get('posture')

    issues = [ledger.Issue(*c) for c in stats['conflicts']] + [ledger.Issue(s, p, '', n) for s, p, n in stats['notes']]
    issues += [x for p in panels for x in panel_lint.duration_issues(p, sid)]
    issues += panel_lint.down_issues(panels, sid, posture) + panel_lint.posture_issues(panels, sid, posture)
    issues += ledger.check(story, lookup=lookup)
    return Solved(scene, issues, {(p.get('panel_index'), a.get('name'), what) for p in panels
                                  for a in (p.get('state') or {}).get('actors') or []
                                  for what, so in (('in frame', a.get('in_frame')), ('placed', a.get('pos'))) if so})


def _key(issue: ledger.Issue) -> tuple:
    return issue.scene_id, issue.panel_index, issue.character, _NUMBER.sub('#', issue.message)


def worse(was: Solved, now: Solved) -> str:
    """Why a patched scene is no better than it was, '' when it is."""
    before, after = Counter(map(_key, was.issues)), Counter(map(_key, now.issues))
    why = []
    if lost := sorted(was.people - now.people, key=str):
        why.append('leaves ' + ', '.join(f'{who} not {what} in P{idx}' for idx, who, what in lost))
    if added := [str(x) for x in now.issues if after[_key(x)] > before[_key(x)]]:
        why.append('adds ' + '; '.join(added)[:600])
    return '; '.join(why) or ('' if before - after else 'solves none of the problems')


def _holder(scene: dict, change: dict) -> dict:
    panel = next((p for p in scene.get('panels', []) if p.get('panel_index') == change['panel_index']), None)
    if panel is None:
        raise ValueError(f"there is no P{change['panel_index']}")
    if not (who := change['character']):
        return panel['state'] if change.get('field') == 'must_show' else panel
    actor = next((a for a in (panel.get('state') or {}).get('actors') or [] if a.get('name') == who), None)
    if actor is None:
        raise ValueError(f"{who} is not in P{change['panel_index']}")
    return actor


def apply(scene: dict, changes: list[dict]) -> None:
    """Write a patch's changes into the scene; ValueError, with some of them written, when one does not fit it."""
    for c in changes:
        holder, field, where = _holder(scene, c), c['field'], f"P{c['panel_index']} {c['character'] or 'panel'}.{c['field']}"
        now, new = holder.get(field), c['new']
        if field in PATCH_TEXTS:
            if not c['old'] or (now or '').count(c['old']) != 1:
                raise ValueError(f"{where} does not have {c['old']!r} exactly once")
            new = now.replace(c['old'], new)
        elif (now or '') != (c['old'] or ''):
            raise ValueError(f"{where} is {now!r}, not {c['old']!r}")
        if isinstance(new, str) and _SPOKEN.findall(new) != _SPOKEN.findall(str(now or '')):
            raise ValueError(f'{where} changes what is said')
        holder[field] = new


_ACTORS_OWN = frozenset({'pose', 'sits_on', 'end_posture', 'head_direction', 'chest_direction', 'gaze_target'})
_WORDS = {'sits_on': (*SITS_ON, ''), 'end_posture': POSTURES}


def changes_of(scene: dict, patch: dict) -> list[dict]:
    """The model's patch as [{panel_index, character, field, old, new}], `old` read from the scene."""
    out = []
    for e in patch.get('edits') or []:
        field = e['field']
        if bool(e['character']) != (field in _ACTORS_OWN) and field != 'motion_action':
            raise ValueError(f"{field} is a {'person' if field in _ACTORS_OWN else 'panel'}'s field")
        if e['new'] not in _WORDS.get(field, (e['new'],)):
            raise ValueError(f"{field} is one of {', '.join(w or 'empty' for w in _WORDS[field])}, not {e['new']!r}")
        change = {k: e[k] for k in ('panel_index', 'character', 'field', 'old', 'new')}
        if field not in PATCH_TEXTS:
            change['old'] = _holder(scene, e).get(field)
        if field == 'must_show':
            change['new'] = [n.strip() for n in e['new'].split(',') if n.strip()]
            for name in change['new']:
                _holder(scene, {**e, 'character': name})
        if field == 'duration':
            try:
                change['new'] = round(float(e['new']))
            except ValueError:
                raise ValueError(f"duration {e['new']!r} is no number") from None
            if change['new'] <= (change['old'] or 0):
                raise ValueError('a clip may only get longer')
        out.append(change)
    for pl in patch.get('placements') or []:
        actor = _holder(scene, pl)
        out += [{'panel_index': pl['panel_index'], 'character': pl['character'], 'field': field,
                 'old': actor.get(field), 'new': new}
                for field, new in (('position', pl['position']), ('placement', {k: pl[k] for k in SPOT}))]
    if not out:
        raise ValueError('it changes nothing')
    return out


def _places(scene: dict, lookup) -> dict:
    """Place → its size and each anchor's spot and size, in metres."""
    out = {}
    for place in ledger.scene_places(scene):
        if a := ledger.location_anchors(place, lookup):
            w, d = a['room_m']
            out[place] = {'size_m': [w, d], 'anchors': {
                o['id']: {'x': round(o.get('x', 0.5) * w, 1), 'y': round(o.get('y', 0.5) * d, 1),
                          **({'size': [round(o['width_x'] * w, 1), round(o['depth_y'] * d, 1), o.get('height_m')]}
                             if o.get('width_x') and o.get('depth_y') else {})}
                for o in (*a.get('objects', []), *a.get('zones', [])) if o.get('id')}}
    return out


def _brief(panel: dict, solved: dict, scene: dict, lookup) -> dict:
    """A panel for the model: its texts as stored (snippets are matched there), the rest as computed."""
    out = {k: solved[k] for k in _SHOWN if solved.get(k) not in (None, '')}
    if (a := ledger.location_anchors(ledger.panel_place(solved, scene), lookup)) and solved.get('camera_x') is not None:
        out['camera_m'] = [round(solved['camera_x'] * a['room_m'][0], 1), round(solved['camera_y'] * a['room_m'][1], 1),
                           solved.get('camera_z_m')]
    state = solved.get('state') or {}
    out['must_show'] = state.get('must_show')
    out['focus'] = (solved.get('drama_requirements') or {}).get('focus_priority')
    out['actors'] = [{k: x[k] for k in _ACTOR if x.get(k) not in (None, '')} for x in state.get('actors') or []]
    out['props'] = [{k: x.get(k) for k in ('name', 'position')} for x in state.get('props') or []]
    return out | {k: panel[k] for k in PATCH_TEXTS if panel.get(k)}


def _ask(scene: dict, was: Solved, problems: list, refused: list[str], lookup) -> str:
    panels = [_brief(p, s, was.scene, lookup) for p, s in zip(scene['panels'], was.scene['panels'])]
    return '\n\n'.join(filter(None, (
        ASK, 'PROBLEMS:\n' + '\n'.join(f'- {x}' for x in problems),
        refused and 'YOUR LAST PATCHES THAT WERE REFUSED; solve these problems another way:\n' + '\n'.join(f'- {r}' for r in refused),
        'ANCHORS:\n' + json.dumps(_places(scene, lookup), ensure_ascii=False),
        'PANELS:\n' + json.dumps(panels, ensure_ascii=False, indent=1))))


def patch_scene(story: list[dict], i: int, lookup, aspect: str, llm: BaseLLM, cast: dict | None = None) -> dict:
    """{'scene_id', 'patches': [{'solves', 'reason', 'changes'}] in the order they apply, 'unsolved': [problem]}."""
    story, sid = copy.deepcopy(story), story[i].get('scene_id')
    was, kept, refused = solve(story, i, lookup, aspect, cast), [], []
    for _ in range(TRIES):
        if not (problems := [x for x in was.issues if x.scene_id == sid]):
            break
        try:
            reply = llm.make_json(_ask(story[i], was, problems, refused, lookup), PANEL_PATCH_SCHEMA)
        except Exception as e:
            logger.warning(f'  ⚠️  S{sid}: no patches ({e})')
            break
        refused = []
        for patch in (reply or {}).get('patches') or []:
            trial = copy.deepcopy(story)
            try:
                apply(trial[i], changes := changes_of(trial[i], patch))
                now = solve(trial, i, lookup, aspect, cast)
                why = worse(was, now)
            except (ValueError, KeyError) as e:
                why = str(e)
            if why:
                logger.info(f"    ↩️  S{sid}: refused ({patch.get('reason', '')}): {why}")
                refused.append(f"{json.dumps(patch, ensure_ascii=False)}: {why}")
                continue
            left = Counter(map(_key, now.issues))
            kept.append({'solves': [str(x) for x in was.issues if not left[_key(x)]], 'reason': patch.get('reason', ''),
                         'changes': changes})
            story, was = trial, now
        if not refused:
            break
    return {'scene_id': sid, 'patches': kept, 'unsolved': [str(x) for x in was.issues if x.scene_id == sid]}


def patch_story(story: list[dict], chosen: list[int], lookup, aspect: str, llm: BaseLLM, cast: dict | None = None,
                workers: int = 4) -> list[dict]:
    with ThreadPoolExecutor(max_workers=workers) as ex:
        return list(ex.map(lambda i: patch_scene(story, i, lookup, aspect, llm, cast), chosen))


def apply_all(scenes: list[dict], found: list[dict]) -> tuple[int, list[str]]:
    """→ (patches written, why each other one was not): a patch goes in whole or not at all."""
    done, refused = 0, []
    by_id = {s.get('scene_id'): n for n, s in enumerate(scenes)}
    for entry in found:
        for patch in entry['patches']:
            what = f"S{entry['scene_id']} {patch['reason']}"
            if (n := by_id.get(entry['scene_id'])) is None:
                refused.append(f'{what}: the screenplay has no such scene')
                continue
            trial = copy.deepcopy(scenes[n])
            try:
                apply(trial, patch['changes'])
            except ValueError as e:
                refused.append(f'{what}: {e}')
                continue
            scenes[n] = trial
            done += 1
    return done, refused
