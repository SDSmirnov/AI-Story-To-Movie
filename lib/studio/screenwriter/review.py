"""Script review between the episode breakdown and the scene passes: a critic per episode names what fails as drama
(`script_critic.md`), an editor rewrites only the episodes it faulted, under the breakdown's own rules."""
import copy
import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor

from lib.core.prompts import keep_beats
from lib.core.schemas import SCRIPT_CRITIQUE_SCHEMA
from lib.core.utils import panel_counts, panel_counts_text
from lib.llm.base import BaseLLM, accepted
from lib.studio.continuity import ledger
from lib.studio.screenwriter import cast
from lib.studio.qa import plan_lint
from lib.studio.screenwriter.episodes import canonical_people, detour_ids_of, episodes_brief, fit_scenes

logger = logging.getLogger(__name__)

EDITOR = ("Rewrite EPISODE {episode_id} below to fix every issue the script editor found; keep everything else as it "
          "is. Where a fix conflicts with the rules above, the rules win. A panel turned into an ECU of a thing (a lighter's base, a button) "
          "keeps no face in its ACTION. Return the whole episode in the same JSON format, with its episode_id, without raw_narrative.")


# a review replies in ~2k after ≤31k of thought (DeepSeek, muse-ember 2026-12-18); a looping one stops here, not at
# the plan's 164k (DeepSeek thought 164k, its checklist repeated 59 times, and answered nothing)
CRITIC_REPLY_TOKENS = 48_000
EDITS = 2  # editor calls per faulted episode: a rejected rewrite is asked for once more, with the reason
_CLIFFHANGER = re.compile(r'^P\d+ \[\s*cliffhanger\b', re.M)  # the paywall freeze a series ends on


def _news(issues: list, before: list, limit: int = 600) -> str:
    """The issues not among `before`, for the editor's next try."""
    return '; '.join(x for x in map(str, issues) if x not in set(map(str, before)))[:limit]


def _cliffhanger(episode: dict) -> bool:
    return any(_CLIFFHANGER.search(s.get('scene_instructions') or '') for s in episode.get('scenes') or [])


_SCENE_NAMED = re.compile(r'\bS(?:cene |\d+\.)(\d+)', re.I)  # 'Scene 2 P6', plan_lint's 'S1.2 P12'
_SHOT_SCALE = re.compile(r'^(P\d+ \[[^|\]\n]*\|\s*)([^|\]\n]*?)(?=\s*[|\]])', re.M)


def _keep_scales(draft: dict, got: dict, issues: list[dict]) -> None:
    """The panels of a scene no issue names keep the draft's shot scales; an issue naming no scene opens them all."""
    named = [_SCENE_NAMED.findall(f"{x['problem']} {x['fix']}") for x in issues]
    if not all(named):
        return
    faulted, drafts = {int(n) for found in named for n in found}, {s.get('scene_local_id'): s for s in draft['scenes']}
    for scene in got['scenes']:
        sid, text = scene.get('scene_local_id'), scene.get('scene_instructions') or ''
        scales = [m[2] for m in _SHOT_SCALE.finditer((drafts.get(sid) or {}).get('scene_instructions') or '')]
        if sid not in faulted and scales and len(scales) == len(_SHOT_SCALE.findall(text)):
            kept = iter(scales)
            scene['scene_instructions'] = _SHOT_SCALE.sub(lambda m: m[1] + next(kept), text)


def _neighbours(episodes: list, i: int, previously: str = '') -> str:
    """The episodes either side; before the first, the previous chapter (`previously.load`) when there is one."""
    chapter = [f"BEFORE (the previous chapter):\n{previously}"] if previously and not i else []
    return '\n'.join(chapter + [
        f"{label} (episode {e['episode_id']}): {e.get('rewritten_condensed_narrative', '')}"
        for label, e in (('BEFORE', episodes[i - 1] if i else None),
                         ('AFTER', episodes[i + 1] if i + 1 < len(episodes) else None)) if e])


def critique(episodes: list, i: int, prompts: dict, llm: BaseLLM, previously: str = '', limits: str = '') -> list[dict]:
    """At most 5 issues of one episode; `limits`: what a fix may add (the BIBLE DETOURS, the panels a scene takes)."""
    try:
        reply = llm.make_json(f"{prompts.get('script_critic', '')}\n\n{limits}\n\n{_neighbours(episodes, i, previously)}"
                              f"\n\nEPISODE:\n"
                              f"{json.dumps(episodes[i], ensure_ascii=False, indent=1)}", SCRIPT_CRITIQUE_SCHEMA,
                              **accepted(llm.make_json, max_tokens=CRITIC_REPLY_TOKENS))
    except Exception as e:
        logger.warning(f"  ⚠️  Episode {episodes[i]['episode_id']}: no script review ({e})")
        return []
    return [x for x in (reply or {}).get('issues') or [] if x.get('problem') and x.get('fix')][:5]


def review(screenplay: dict, prompts: dict, config: dict, llm: BaseLLM, character_info: dict | None = None,
           workers: int = 4, scope: dict | None = None, text: str = '') -> tuple[dict, list[dict]]:
    """→ (the screenplay with each faulted episode rewritten, [{episode_id, issues, kept, rejected}]): `kept` is
    'draft' or 'rewrite', `rejected` why each refused rewrite was refused. The editor also gets the
    draft's script errors (`plan_lint`), its continuity issues (ledger) and the lines and thoughts of the text (`text`, else the episodes'
    raw_narrative) its panels lose. A rewrite that adds continuity issues, repeated lines or script errors, voices less of
    the text, speaks a line neither the draft nor the source has, or loses the draft's cliffhanger, is asked for once
    more with that reason (Sevens.07: one critic's flashback outside the bible cost four good fixes); a second such
    rewrite is dropped and the draft episode kept."""
    episodes = screenplay.get('episodes') or []
    if not episodes:
        return screenplay, []
    brief, schema = episodes_brief(prompts, config, character_info, scope)
    detour_ids = detour_ids_of(scope)
    options = panel_counts(config)
    item = copy.deepcopy(schema['properties']['episodes']['items'])  # the source passage is kept, not retyped
    item['properties'].pop('raw_narrative', None)
    item['required'] = [r for r in item.get('required', []) if r != 'raw_narrative']
    fixed = {'type': 'object', 'properties': {'episodes': {'type': 'array', 'items': item, 'maxItems': 1}},
             'required': ['episodes']}

    # a weak model copies the whole chapter into every episode's raw_narrative: once is the text
    source = text or '\n'.join(dict.fromkeys(e.get('raw_narrative') or '' for e in episodes))

    def clashes(eps: list[dict]) -> list:  # raw_narrative is not the editor's to change
        return ledger.screenplay_issues({'episodes': [{**e, 'raw_narrative': ''} for e in eps]}, character_info, detour_ids)

    def seams(eps: list[dict]) -> list:
        return plan_lint.repeated_issues({'episodes': eps}, source) + clashes(eps)

    torn, clashing = seams(episodes), clashes(episodes)

    def edit(i: int, issues: list[dict]) -> dict:
        draft = episodes[i]
        errors = plan_lint.form_issues({'episodes': [draft]}, source, counts=options)
        lost = plan_lint.episode_beat_issues(screenplay, source, i, keep_beats(config))
        own = [x for x in clashing if str(x.scene_id).split('.')[0] == str(draft['episode_id'])]
        issues = issues + [{'problem': x, 'fix': 'as the error says'} for x in dict.fromkeys(map(str, errors + lost + own))]
        if not issues:
            return draft
        ask = (f"{brief}{EDITOR.format(episode_id=draft['episode_id'])}\n\nISSUES:\n"
               + '\n'.join(f"- {x['problem']} → {x['fix']}" for x in issues)
               + f"\n\nEPISODE:\n{json.dumps(draft, ensure_ascii=False, indent=1)}")
        reason, tried = '', rejected.setdefault(draft['episode_id'], [])
        for _ in range(EDITS):
            try:
                reply = llm.make_json(ask + (f"\n\nYOUR LAST REWRITE WAS REJECTED: {reason}. Rewrite the episode "
                                             "again: drop the fix that caused it, keep the others." if reason else ''),
                                      fixed)
            except Exception as e:
                logger.warning(f"  ⚠️  Episode {draft['episode_id']}: the editor failed ({e}), the draft stands")
                tried.append(f'the editor failed ({e})')
                return draft
            got = ((reply or {}).get('episodes') or [None])[0]
            if not got or not got.get('scenes'):
                tried.append(reason := 'it returned no episode')
                continue
            got |= {'episode_id': draft['episode_id'], 'raw_narrative': draft.get('raw_narrative', '')}
            _keep_scales(draft, got, issues)
            got = canonical_people(fit_scenes({'episodes': [got]}, options), character_info or {})['episodes'][0]
            if not (reason := rejection(got, errors)):
                return got
            logger.warning(f"  ⚠️  Episode {draft['episode_id']}: the rewrite {reason}")
            tried.append(reason)
        logger.warning(f"  ⚠️  Episode {draft['episode_id']}: no rewrite passed, the draft stands")
        return draft

    def rejection(got: dict, errors: list) -> str:
        """Why a rewrite of an episode is worse than its draft, '' when it is not."""
        draft = next(e for e in episodes if e['episode_id'] == got['episode_id'])
        i = episodes.index(draft)
        if added := plan_lint.added_lines(draft, got, source):
            return f"invents {added}, a line neither the draft nor the source has"
        if _cliffhanger(draft) and not _cliffhanger(got):
            return "drops the draft's cliffhanger"
        if len(new := plan_lint.form_issues({'episodes': [got]}, source, counts=options)) > len(errors):
            return "adds script errors: " + _news(new, errors)
        trial = {'episodes': episodes[:i] + [got] + episodes[i + 1:]}
        if plan_lint.voiced(trial, source) < plan_lint.voiced(screenplay, source) \
                or plan_lint.reach(trial, source) < plan_lint.reach(screenplay, source):
            lost = plan_lint.episode_beat_issues(trial, source, i, keep_beats(config))
            return "voices less of the text" + (': ' + '; '.join(map(str, lost))[:600] if lost else '')
        if len(new := seams(trial['episodes'])) > len(torn):
            return "breaks continuity: " + _news(new, torn)
        return ''

    rejected: dict[int, list[str]] = {}
    with ThreadPoolExecutor(max_workers=max(1, min(workers, len(episodes)))) as ex:
        limits = cast.story_block({'detours': scope['detours']}) if (scope or {}).get('detours') is not None else ''
        limits += (f"\n\nPANELS PER SCENE: {panel_counts_text(config)}. A fix keeps every scene within them: a beat "
                    "added to a full scene splits it in two, or takes the place of a weaker panel where a fix adds no scene.")
        issues = list(ex.map(lambda i: critique(episodes, i, prompts, llm, (scope or {}).get('previously', ''), limits),
                              range(len(episodes))))
        for e, found in zip(episodes, issues):
            for x in found:
                logger.info(f"  📝 Episode {e['episode_id']}: {x['problem']} → {x['fix']}")
        revised = list(ex.map(edit, range(len(episodes)), issues))
    kept = episodes
    for i, got in enumerate(revised):  # each passed beside the others' drafts: now beside their rewrites
        trial = [*kept[:i], got, *kept[i + 1:]]
        if len(new := seams(trial)) > len(old := seams(kept)):
            rejected[got['episode_id']].append(reason := f"clashes with another rewrite: {_news(new, old)}")
            logger.warning(f"  ⚠️  Episode {got['episode_id']}: the rewrite {reason}, the draft stands")
            continue
        kept = trial
    return {**screenplay, 'episodes': kept}, [
        {'episode_id': e['episode_id'], 'issues': x, 'kept': 'draft' if r is e else 'rewrite',
         **({'rejected': rejected[e['episode_id']]} if rejected.get(e['episode_id']) else {})}
        for e, r, x in zip(episodes, kept, issues)]
