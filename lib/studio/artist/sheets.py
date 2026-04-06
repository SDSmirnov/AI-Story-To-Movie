"""Per scene: blocking sketches, backgrounds as the panel's render gets them (an extra view inset) and static renders as three
grids side by side, a row per panel."""
import logging
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from lib.core.project import Project
from lib.studio.geometry.blocking.blocking import parse_aspect
from lib.studio.geometry.blocking.blocking_sketch import render_blockings, scene_blockings
from lib.studio.geometry.blocking.sketch_textures import textured
from lib.studio.refs.ref_errors import RefResolutionError
from lib.studio.refs.ref_resolver import resolve_panel_refs

logger = logging.getLogger(__name__)

ROW_H, CAP, GUTTER = 560, 36, 40
_INSET = 0.4  # an extra view's size in its cell


def _shape(cells: list, default: float) -> float:
    """The widest image's width / height, so a widened blocking sketch shows whole, not only its frame band."""
    ratios = []
    for path, *_ in cells:
        if path and path.exists():
            with Image.open(path) as img:
                ratios.append(img.width / img.height)
    return max(ratios, default=default)


def _cell(path: Path | None, w: int, h: int) -> Image.Image:
    if not (path and path.exists()):
        return Image.new('RGB', (w, h), (225, 225, 225))
    with Image.open(path) as src:
        scale = min(w / src.width, h / src.height)  # fit, never crop: a sketch's dimmed sides are the point
        img = src.convert('RGB').resize((max(1, round(src.width * scale)), max(1, round(src.height * scale))))
    cell = Image.new('RGB', (w, h), 'white')
    cell.paste(img, ((w - img.width) // 2, (h - img.height) // 2))
    return cell


def compose(grids: list[list], ratios: list[float], cols: int | None = None, row_h: int = ROW_H) -> Image.Image:
    """Grids of (path, caption[, inset path]) side by side, `cols` cells wide (None: 2 for 4 or 6 panels, else 3); cell k
    of every grid shares a row."""
    widths = [round(row_h * r) for r in ratios]
    cols = cols or (2 if max(map(len, grids)) in (4, 6) else 3)
    rows = math.ceil(max(map(len, grids)) / cols)
    sheet = Image.new('RGB', (cols * sum(widths) + GUTTER * (len(grids) - 1), rows * (row_h + CAP)), 'white')
    draw, font = ImageDraw.Draw(sheet), ImageFont.load_default(size=20)
    x0 = 0
    for cells, cw in zip(grids, widths):
        for k, (path, caption, *inset) in enumerate(cells):
            x, y = x0 + k % cols * cw, k // cols * (row_h + CAP)
            sheet.paste(_cell(path, cw, row_h), (x, y + CAP))
            for extra in inset:
                w, h = round(cw * _INSET), round(row_h * _INSET)
                sheet.paste(_cell(extra, w, h), (x + cw - w, y + CAP + row_h - h))
            draw.text((x + 8, y + 8), caption, fill='black', font=font)
            draw.rectangle([x, y, x + cw - 1, y + CAP + row_h - 1], outline='black', width=2)
        x0 += cols * cw + GUTTER
    return sheet


def _state_words(panel: dict) -> str:
    """What must match from shot to shot: each prop's stated condition and hand."""
    props = (panel.get('state') or {}).get('props') or []
    return '; '.join(f"{p.get('name')}: {', '.join(said)}" for p in props if (said := [w for w in (
        p.get('condition'), p.get('hand') and f"hand: {p['hand']}") if w]))


def contact_sheet(project: Project, scene: dict, aspect: str) -> Path:
    """The scene's panels in order, on one sheet: a sail, a side or a hand that changes at a cut shows before a clip is paid for."""
    sid, cells = scene['scene_id'], []
    for p in scene.get('panels', []):
        scale = p.get('scale') or (p.get('drama_requirements') or {}).get('shot_scale', '')
        cells.append((project.panels_dir / f"{sid:03d}_{p['panel_index']:02d}_static.png",
                      ' | '.join(filter(None, [f"P{p['panel_index']} {scale}".strip(), _state_words(p)]))))
    out = project.output_dir / f'scene_{sid:03d}_contact_sheet.png'
    compose([cells], [_shape(cells, (lambda w, h: w / h)(*parse_aspect(aspect)))], row_h=ROW_H * 3 // 4).save(out)
    return out


def _background(panel: dict, scene: dict, project: Project) -> tuple[Path | None, str]:
    """(picture, name) of the panel's first location reference as its render gets it: the view, its variation, or a plate."""
    if not (name := (panel.get('location_references') or [''])[0]):
        return None, ''
    caption = name.rsplit('-View-', 1)[-1]
    try:
        refs = resolve_panel_refs(panel, scene, project, include_prior_shot=False).refs
    except RefResolutionError as exc:
        logger.warning(f"  ⚠️  S{scene['scene_id']} P{panel['panel_index']}: {exc}")
        return None, f'{caption} (missing)'
    ref = next((r for r in refs if r.name == name), None)
    note = ref and (ref.variation or (ref.kind == 'plate' and 'plate'))
    return ref and ref.png_path, f'{caption} ({note})' if note else caption


def build_sheets(project: Project, scenes: list[dict], aspect: str) -> list[Path]:
    found = scene_blockings(scenes, project.character_info.get, aspect, images=project.character_images)
    try:
        rendered = render_blockings([b for *_, b in found], project.ref_dir)
    except RuntimeError as exc:
        logger.warning(f'  ⚠️  Sketches not rendered: {exc}')
        rendered = {}
    panels = {(s['scene_id'], p['panel_index']): p for s in scenes for p in s.get('panels', [])}
    sketch = {(sid, pid): textured(b, rendered.get(b), panels[sid, pid], project) for sid, pid, b in found}
    panel_ratio = (lambda w, h: w / h)(*parse_aspect(aspect))
    written = []
    for scene in scenes:
        sid, sketches, views, renders = scene['scene_id'], [], [], []
        for p in scene.get('panels', []):
            idx, (view, name) = p['panel_index'], _background(p, scene, project)
            tag = f"P{idx} {(p.get('drama_requirements') or {}).get('shot_scale', '')}"
            sketches.append((sketch.get((sid, idx)), tag))
            extra = p.get('extra_location') or {}
            inset = project.character_images.get(extra.get('ref'))
            views.append((view, f"{tag}  {name}"
                          + (f" + {', '.join(extra['shows'])}" if inset else ''), *([Path(inset)] if inset else [])))
            renders.append((project.panels_dir / f'{sid:03d}_{idx:02d}_static.png', tag))
        out = project.output_dir / f'scene_{sid:03d}_sketch_background_render.png'
        compose([sketches, views, renders],
                [_shape(sketches, panel_ratio), _shape(views, 16 / 9), _shape(renders, panel_ratio)]).save(out)
        written.append(out)
    return written
