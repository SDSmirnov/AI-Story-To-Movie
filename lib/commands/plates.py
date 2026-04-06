"""plates: render outdoor backgrounds from the panels' own cameras (AI_PLATES)."""
import logging
import sys

from lib.commands.common import _make_llm, _make_vision_llm
from lib.core.project import QA_JUDGE_MODEL, QA_REASONING_EFFORT, load_project
from lib.studio.artist.plate_render import MAX_EDITS, plan_plates, render_plates
from lib.studio.artist.render_utils import _load_scenes
from lib.studio.continuity import lost_found
from lib.studio.geometry.blocking.blocking_sketch import scene_blockings
from lib.studio.geometry.render3d.factory import get_engine
from lib.studio.refs.plates import plates_on, write_index
from lib.studio.refs.ref_store import load_character_refs

logger = logging.getLogger(__name__)


def cmd_plates(args):
    project, prompts, config = load_project(style=args.style)
    load_character_refs(project)
    aspect = config['image_generation'].get('aspect_ratio', '9:16')
    scenes = _load_scenes(project)
    lost_found.dress(scenes, project.ref_dir, project.character_info.get, aspect)
    found = [f for f in scene_blockings(scenes, project.character_info.get, aspect,
                                        None if args.scene == 'all' else int(args.scene), project.character_images)
             if args.panel in ('all', str(f[1]))]
    panels = {(s['scene_id'], p['panel_index']): p for s in scenes for p in s.get('panels', [])}
    jobs = plan_plates(found, panels, project, args.force)
    todo = [j for j in jobs if not j.done]
    for job in jobs:
        logger.info(f"  {job.plate.status if job.plate else 'to render':<9} {job.name}  "
                    f"{', '.join(f'S{s}P{p}' for s, p in job.panels)}")
    logger.info(f"📋 {len(jobs)} plate(s) for {sum(len(j.panels) for j in jobs)} panel(s): {len(todo)} to render, "
                f"up to {len(todo) * (MAX_EDITS + 1)} image(s)")
    if args.dry_run:
        return
    if not todo:
        write_index(scenes, project)
        return
    if not get_engine().available():
        logger.error('❌ The 3D engine is not available; plates are drawn from sketches')
        sys.exit(1)
    llm = _make_llm(args.llm, project, system_prompt=prompts.get('screenplay', ''))
    judge = _make_vision_llm(args.llm, project, system_prompt=prompts.get('screenplay', ''), model=QA_JUDGE_MODEL,
                             reasoning_effort=QA_REASONING_EFFORT)
    left = render_plates(jobs, project, llm, judge)
    write_index(scenes, project)
    logger.info(f"\n✅ {len(jobs) - len(left)} plate(s) passed")
    for job in left:
        logger.warning(f"  ⚠️  {job.name}: {job.plate.status if job.plate else 'not finished'}; "
                       f"{', '.join(f'S{s}P{p}' for s, p in job.panels)} keep the predefined view")
    if not plates_on():
        logger.warning('  ⚠️  AI_PLATES is not 1: panel renders will not use them')
    if any(job.plate is None for job in left):
        sys.exit(2)


def register(sub):
    p = sub.add_parser('plates', help="Render outdoor backgrounds from the panels' own cameras (used with AI_PLATES=1)")
    p.add_argument('scene', nargs='?', default='all', help='Scene number or "all"')
    p.add_argument('panel', nargs='?', default='all', help='Panel number or "all"')
    p.add_argument('--dry-run', action='store_true', help='List the plates, render nothing')
    p.add_argument('--force', action='store_true', help='Render existing plates again')
    p.set_defaults(func=cmd_plates)
