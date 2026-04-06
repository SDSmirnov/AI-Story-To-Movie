"""Shared render task runner and scene loading."""
import json
import logging
import os
import re
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from lib.core.project import Project
from lib.studio.bible.ref_names import match_ref
from lib.studio.continuity.ledger import area_of, location_anchors, panel_place, vehicle_names
from lib.studio.geometry.blocking.blocking_sketch import scene_blockings

logger = logging.getLogger(__name__)


def lean_panel_prompt() -> bool:
    """AI_PANEL_PROMPT=lean (A/B): lean_panel's tagged prompt and short captions."""
    return os.getenv('AI_PANEL_PROMPT') == 'lean'


def ref_text(info: dict) -> str:
    """A reference's description for its caption: in full, or in a lean prompt the short one, without the words its
    picture was made from (studio light, backdrop, the whole layout of a view)."""
    long, short = info.get('visual_desc') or '', info.get('video_visual_desc') or ''
    return short or long if lean_panel_prompt() else long or short


def _run_render_tasks(render, tasks: list, describe, workers: int) -> None:
    """Run render(task) for every task in a thread pool and report the ones that raised.

    A bare executor.map() whose result is never read drops worker exceptions: the
    image is simply missing and nothing is logged.
    """
    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = [(task, executor.submit(render, task)) for task in tasks]
    failed = 0
    for task, future in futures:
        if future.exception() is not None:
            failed += 1
            logger.error(f"  ❌ Render crashed for {describe(task)}", exc_info=future.exception())
    if failed:
        logger.error(f"  ❌ {failed}/{len(tasks)} render task(s) crashed — see tracebacks above")


def missing_scenes(output_dir: Path, scenes: list) -> list[str]:
    """The planned scenes missing from the episodes written so far, up to the last of them: a failed one is skipped, and
    the stages after the screenplay went on over the hole (Prize-v3 lost its ending)."""
    try:
        plan = json.loads((output_dir / 'animation_episodes.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return []
    written = Counter(s.get('episode_id') for s in scenes)
    last = max(filter(None, written), default=0)
    return [f"Episode {number}: {have} of {planned} planned scenes written; run screenplay RESUME=1"
            for ep in plan.get('episodes') or []
            if 0 < (number := ep.get('episode_id') or 0) <= last and (have := written[number]) < (planned := len(ep.get('scenes') or []))]


def _load_scenes(project: Project) -> list:
    """
    Load scenes from animation_metadata.json (single source of truth).
    Falls back to per-episode *_refined.json files if metadata doesn't exist yet.
    """
    meta_path = project.output_dir / "animation_metadata.json"
    if meta_path.exists():
        try:
            data = json.loads(meta_path.read_text(encoding='utf-8'))
            scenes = data.get('scenes', [])
            logger.info(f"  📋 Loaded {len(scenes)} scene(s) from animation_metadata.json")
            for line in missing_scenes(project.output_dir, scenes):
                logger.warning(f"  ⚠️  {line}")
            return scenes
        except Exception as e:
            logger.warning(f"  ⚠️  Could not read animation_metadata.json: {e}")

    # Fallback: collect from per-episode refined files
    logger.warning("  ⚠️  animation_metadata.json not found, falling back to per-episode refined JSONs")
    scenes = []
    for json_path in sorted(project.output_dir.glob("animation_episode_scenes_*_refined.json")):
        try:
            data = json.loads(json_path.read_text(encoding='utf-8'))
            scenes.extend(data.get('scenes', []))
        except Exception as e:
            logger.warning(f"  ⚠️  Could not read {json_path}: {e}")
    return scenes


def unrendered_views(scenes: list, project: Project) -> list[str]:
    """location_references (extra views and composite inner refs too) with a JSON but no PNG: known_refs would drop them silently."""
    names = list(dict.fromkeys(
        r for s in scenes for p in s.get('panels', [])
        for r in [
            *(p.get('location_references') or []),
            (p.get('extra_location') or {}).get('ref'),
            *([(p.get('composite') or {}).get('inner_ref')]
              if isinstance(p.get('composite'), dict) else []),
        ]
        if isinstance(r, str) and r.strip()
    ))
    return [n for n in names if (ref := match_ref(n, project.character_info)) and ref not in project.character_images]


def unrendered_people(scenes: list, project: Project) -> list[str]:
    """Characters panels show that have a JSON but no PNG: named in the prompt alone, a known name is drawn as whoever
    the model knows by it."""
    names = dict.fromkeys(r for s in scenes for p in s.get('panels', []) for r in p.get('references') or [] if isinstance(r, str))
    return [n for n in names if (ref := match_ref(n, project.character_info)) and ref not in project.character_images
            and project.character_info[ref].get('type') == 'Character']


def require_rendered_refs(scenes: list, project: Project) -> None:
    """Exit 2 before the first panel when a place or a person of these scenes has no picture; a prop's is only logged."""
    views, people = unrendered_views(scenes, project), unrendered_people(scenes, project)
    if views:
        logger.error(f"❌ Location views without a PNG: {', '.join(views)}. Run `make room-views VIEWS=used` first.")
    if people:
        logger.error(f"❌ Characters without a PNG: {', '.join(people)}. Run `make refs NO_ROOMS=1` first.")
    if views or people:
        sys.exit(2)


def unlaid_places(scenes: list, project: Project, aspect: str) -> dict[str, list[str]]:
    """Place → its panels with people in frame that get no blocking and no sketch, since the place has no anchors. A
    vehicle has none by nature."""
    lookup, vehicles = project.character_info.get, vehicle_names(project.character_info)
    laid, out = {(sid, pid) for sid, pid, _ in scene_blockings(scenes, lookup, aspect)}, {}
    for scene in scenes:
        for panel in scene.get('panels', []):
            place, at = panel_place(panel, scene), (scene.get('scene_id'), panel.get('panel_index'))
            if at not in laid and area_of(place) not in vehicles and not location_anchors(place, lookup) and any(
                    a.get('in_frame') for a in (panel.get('state') or {}).get('actors') or []):
                out.setdefault(area_of(place), []).append('S{}P{}'.format(*at))
    return out


def require_layouts(scenes: list, project: Project, aspect: str, allowed: bool = False) -> None:
    """Exit 2 before the first panel when people stand in a place without anchors, unless `allowed`: the model would
    place them anew in every shot."""
    if not (found := unlaid_places(scenes, project, aspect)):
        return
    where = '; '.join(f"{place or '(no place)'}: {', '.join(panels)}" for place, panels in found.items())
    if allowed:
        logger.warning(f"⚠️  No anchor_points, people placed by the model: {where}")
        return
    logger.error(f"❌ No anchor_points, so no sketch and no camera: {where}. Run `make room-plan` for the place, stage the "
                 "panels in one that has them, or pass --allow-missing-anchors (ALLOW_MISSING_ANCHORS=1).")
    sys.exit(2)


def known_refs(names: list[str], images: dict) -> list[str]:
    """Ref names for `names` in order, deduped, spelling variants resolved by match_ref ('Kennō' → 'Kenno');
    names with no ref (props never cast) are logged and dropped."""
    found = {n: match_ref(n, images) for n in dict.fromkeys(names)}
    if missing := [n for n, ref in found.items() if not ref]:
        logger.warning(f"  ⚠️  No ref for {missing}")
    return list(dict.fromkeys(ref for ref in found.values() if ref))


def _inset_label(ref, info: str) -> str:
    """What the inset is to the panel and where: a screen's picture, a window's far side, a scope's field of view."""
    at = f" ({ref.device_anchor.strip('[] ').replace('-', ' ')})" if ref.device_anchor else ''  # an id may be lettered
    if ref.composite_kind == 'screen':
        place = f"the picture shown on the screen{at}: flat in the screen's plane, cut by its edges, lit by its own glow"
    elif ref.composite_kind == 'optical':
        place = f"what the lens of the optical device{at} shows: it fills the device's field of view, nothing outside it"
    else:
        seen, side = ('what is', 'indoors') if ref.composite_mode == 'inside_out' else ('the interior', 'outside')
        place = f"{seen} seen through the window{at} from {side}: beyond the glass, cut by the window's frame"
    return (f"↑ INSET REFERENCE: \"{ref.name}\" — this is {place}. Match its content, layout and appearance exactly, "
            f"and draw it nowhere else; nobody in the panel stands in it.\n{info}\n")


_DRAWN_FROM_TEXT = re.compile(r'↑ (?:CHARACTER|PROP): "([^"]+)"[^\n]*\n(.*)', re.S)


def within_limit(refs: list, taken: int = 0) -> list:
    """refs (each image followed by its label) cut from the end, the least needed, to AI_IMAGE_MAX_REFS images less `taken`.
    A person or prop left without its image keeps its description as a line of text."""
    limit = int(os.getenv('AI_IMAGE_MAX_REFS') or 10)  # what most image models take
    over = [i for i, r in enumerate(refs) if not isinstance(r, str)][max(0, limit - taken):]
    if not over:
        return refs
    cut = {j for i in over for j in (i, i + 1)}
    labels = [r for i, r in enumerate(refs) if i in cut and isinstance(r, str)]
    logger.warning(f"  ⚠️  Over {limit} reference images, not sent: {'; '.join(l.split(chr(10), 1)[0][:60] for l in labels)}")
    told = [f"- {m[1]} — {' '.join(m[2].split())}" for l in labels if (m := _DRAWN_FROM_TEXT.match(l))]
    return [r for i, r in enumerate(refs) if i not in cut] + (
        ['NO REFERENCE IMAGE (draw each, where the panel shows it, from its line):\n' + '\n'.join(told)] if told else [])


OPTICAL_FRAME = ("The WHOLE panel is this place and its people seen through the optical device the panel names: its black mask "
                 "frames the picture, opaque to the panel's edges, with only the thin reticle the panel describes over it and "
                 "no digits or lettering. The device itself, hands and the viewer are not shown.\n")


def resolved_label(ref, info: str) -> str:
    """The label of a ref_resolver.ResolvedRef."""
    if ref.inset:
        return _inset_label(ref, info)
    if ref.kind == 'extra':
        return (f'↑ SCENE ENVIRONMENT, FROM ANOTHER SIDE: "{ref.name}" — the same place, attached only for '
                f"{', '.join(ref.shows)}, which the place's main picture leaves out or cuts: take their shape, count, colour and "
                "material from here, their spot and size in frame from the BLOCKING block. Its camera, framing, light and the rest "
                f"of its view are not the panel's.\n{info}\n")
    label = _ref_label(ref.name, ref.ref_type, info, variation=ref.variation, variation_axes=ref.variation_axes,
                       fallback_variation=ref.fallback_variation, prior_shot=ref.prior_shot)
    return label + OPTICAL_FRAME if ref.composite_kind == 'optical' else label


def _ref_label(name: str, ref_type: str, info: str, *, variation: str | None = None,
               variation_axes: dict | None = None, fallback_variation: str | None = None,
               prior_shot: bool = False) -> str:
    """Return a type-aware annotation label that follows its reference image."""
    if prior_shot:
        return (f"↑ PRIOR SHOT — DETAILS REFERENCE: \"{name}\" — match set dressing, props, surfaces, "
                "lighting, and background details only from this earlier panel; do not copy people, "
                "poses, framing, or action. Canonical references above stay primary.\n"
                f"{info}\n")
    if variation:
        axes = ", ".join(f"{axis}={value}" for axis, value in (variation_axes or {}).items())
        detail = f" ({axes})" if axes else ""
        return (f"↑ SCENE ENVIRONMENT — VARIANT (VARIATION \"{variation}\"{detail}): \"{name}\" — match this "
                "location's architecture, geometry, landmarks and surface materials ONLY, and apply the "
                f"requested variation {variation}{detail} for season/weather/time/density/damage. Do NOT copy "
                "its camera distance, room-depth tunnel or apparent door/wall scale when a BLOCKING SKETCH is "
                "attached — camera distance and object scale in frame come strictly from the BLOCKING SKETCH "
                "and BLOCKING block. The description below names the place's ordinary light, weather and ground: where "
                "they differ, the variation wins.\n"
                f"{info}\n")
    if ref_type in ('Location', 'Room', 'Outdoor') and lean_panel_prompt():
        label = (f"↑ SCENE ENVIRONMENT: \"{name}\" — take this place's architecture, landmarks and surface materials. Its "
                 "camera, framing and scale are not the panel's, nor are its time of day, sky and light sources: a lamp "
                 f"the panel does not light stays dark.\n{info}\n")
    elif ref_type in ('Location', 'Room', 'Outdoor'):
        # the view was rendered once, in one light: copied, a midnight panel on the post came out in blue dusk and
        # with the village lamps lit after its blackout (CRAB S3P3/P8)
        label = (f"↑ SCENE ENVIRONMENT: \"{name}\" — match this location's architecture, wall/door design and surface "
                 "materials ONLY. Do NOT copy its camera distance, room-depth tunnel or apparent door/wall scale when "
                 "a BLOCKING SKETCH is attached — camera distance and object scale in frame come strictly from the "
                 "BLOCKING SKETCH and BLOCKING block. Its time of day, sky, light sources and exposure are not the "
                 "panel's: relight it by the panel's lighting (LIGHT line, lighting_master); a lamp, window or screen the "
                 "panel does not light stays dark.\n"
                 f"{info}\n")
    elif ref_type == 'Vehicle' and '-Interior-' in name:
        # An interior view has its own camera; copying it would override the panel's shot.
        label = (f"↑ VEHICLE INTERIOR: \"{name}\" — match materials, trim, colours and tint only; "
                 f"camera position and seat layout come from the panel description.\n{info}\n")
    elif ref_type in ('Object', 'Vehicle', 'Interface'):
        label = f"↑ PROP: \"{name}\" — match this object's appearance exactly.\n{info}\n"
    else:
        label = f"↑ CHARACTER: \"{name}\" — match face, hair, clothing exactly.\n{info}\n"
    if fallback_variation:
        label = label.rstrip() + (
            f"\nNOTE: requested variation {fallback_variation} is missing; using the base view as fallback.\n"
        )
    return label

