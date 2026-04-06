"""`plates`: which outdoor panels need a picture for their own camera (refs.plates), its render, QA and edits."""
import dataclasses
import io
import logging
import math
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

from lib.studio.artist import plate_prompt
from lib.studio.artist.plate_tone import toned
from lib.studio.artist.render_utils import _run_render_tasks
from lib.studio.geometry.blocking.blocking import Camera, _scale_fov, gate_fits, projector, sun_line
from lib.studio.geometry.blocking.boats import Spot, carried_box
from lib.studio.geometry.blocking.panel_checks import _CLOSE_SCALES
from lib.studio.geometry.blocking.plate_camera import PLATE_GATE, panel_frame
from lib.studio.geometry.blocking.room_model import RoomBlocking, drawn
from lib.studio.geometry.blocking.sketch_specs import plate_spec
from lib.studio.geometry.blocking.sketch_textures import _view_pngs, draw_plate
from lib.studio.geometry.positions.room_solids import _footprint, gap_m, within
from lib.studio.geometry.render3d.lens_lines import view_line
from lib.studio.geometry.rooms.room_models import classify_object
from lib.studio.geometry.rooms.room_sketch import build_sketch_spec, view_openings
from lib.studio.geometry.rooms.street_rules import is_water
from lib.studio.geometry.views.view_catalog import _OUTDOOR_VIEW_SUFFIXES
from lib.studio.geometry.views.view_geometry import OUTDOOR_ASPECT
from lib.studio.qa.room_critic import analyze_plate
from lib.studio.refs.plates import (
    DIRNAME, Plate, Shot, nearest, panel_shot, place_plates, plate_name, source_key,
)

logger = logging.getLogger(__name__)

MAX_EDITS = 2  # of a rendered picture the judge failed
_VIEW_FAR_M, _VIEW_TURN_DEG = 2.5, 20.0
_SIZED = 5  # so many landmarks tell the camera's distance
_STAGE_M = 1.0  # a landmark so near someone is where they act
_MOVED_M = 0.3  # a saved panel camera this far from the computed one is out of date


@dataclass
class Job:
    """One plate and the panels it serves, the widest first: it is made for that panel's camera."""
    shot: Shot
    blocking: RoomBlocking
    panels: list[tuple[int, int]]
    plate: Plate | None = None  # rendered earlier

    @property
    def name(self) -> str:
        return self.plate.name if self.plate else plate_name(self.blocking.location, self.shot)

    @property
    def done(self) -> bool:
        return self.plate is not None and self.plate.status != 'blocked'


def _off_view(b: RoomBlocking) -> bool:
    """The location view shows another picture than this camera sees, and the render invents the rest: shot from over
    _VIEW_FAR_M away, or turned over _VIEW_TURN_DEG and not a part of the view's own frame."""
    view = build_sketch_spec(b.anchors, [f'{b.location}-{b.suffix}'], {}, outdoor=True)['views'][0]
    position, target = view_line(view)
    cam = Camera(tuple(position), tuple(target), view['hfov_degrees'], _scale_fov(view['hfov_degrees'], PLATE_GATE[1] / PLATE_GATE[0]))
    if math.dist(cam.position, b.camera.position) > _VIEW_FAR_M:
        return True
    on, here, there = projector(cam), Shot(b.camera.position, b.camera.target, b.camera.hfov), Shot(cam.position, cam.target, cam.hfov)
    turned = sum(p * q for p, q in zip(here.forward, there.forward)) < math.cos(math.radians(_VIEW_TURN_DEG))
    return turned and not all(z > 0 and 0 <= u <= 1 and 0 <= v <= 1 for u, v, z in map(on, panel_frame(b.camera)))


def wants_plate(b, panel: dict) -> bool:
    """An outdoor shot whose view shows another picture (_off_view). A close shot shows little of the place, a varied
    place has pictures of its own."""
    return (isinstance(b, RoomBlocking) and b.suffix in _OUTDOOR_VIEW_SUFFIXES and not b.screen and b.scale not in _CLOSE_SCALES
            and not panel.get('location_variations') and _off_view(b) and gate_fits(b.aspect, b.camera.hfov, PLATE_GATE))


def plan_plates(found: list[tuple], panels: dict, project, force: bool = False) -> list[Job]:
    """One job per plate the panels need, widest shot first: it serves the narrower ones near it.
    found: (scene id, panel index, blocking); force: as if nothing was rendered yet."""
    def frame_m(b) -> float:
        return math.dist(b.camera.position, b.camera.target) * math.tan(math.radians(b.camera.hfov) / 2)

    jobs: dict[str, list[Job]] = defaultdict(list)
    for sid, pidx, b in sorted((f for f in found if wants_plate(f[2], panels[f[:2]])), key=lambda f: -frame_m(f[2])):
        shot = Shot(b.camera.position, b.camera.target, b.camera.hfov)
        saved = panel_shot(panels[sid, pidx], b.room_m)
        if saved is None or math.dist(saved.position, shot.position) > _MOVED_M:
            logger.warning(f'  ⚠️  S{sid} P{pidx}: its saved camera is out of date, no plate; run positions with --write')
            continue
        here = jobs[b.location]
        if job := next((j for j in here if j.shot.near(shot)), None):
            job.panels.append((sid, pidx))
            continue
        plates = [] if force else place_plates(b.location, project)
        plate = nearest([p for p in plates if p.status == 'passed'], shot) or nearest(plates, shot)
        here.append(Job(plate.shot if plate else shot, b, [(sid, pidx)], plate))
    return [job for place in jobs.values() for job in place]


def render_plates(jobs: list[Job], project, llm, judge) -> list[Job]:
    """Render what is not done. → the jobs left without a passed plate."""
    (Path(project.ref_dir) / DIRNAME).mkdir(parents=True, exist_ok=True)

    def render(job: Job) -> None:
        job.plate = _render(job, project, llm, judge)

    _run_render_tasks(render, [j for j in jobs if not j.done], lambda job: f'plate {job.name}', project.image_workers)
    return [j for j in jobs if not j.plate or j.plate.status != 'passed']


def _render(job: Job, project, llm, judge) -> Plate | None:
    """The best picture of a render and up to MAX_EDITS edits of it, saved with its verdict; None when none could be drawn."""
    b, name = job.blocking, job.name
    views = _view_pngs(b, project)
    truth = f'{b.location}-View-Primary'
    if truth not in views:
        logger.error(f'  ❌ {name}: {truth} has no picture that passed; run room-views first')
        return None
    png = Path(project.ref_dir) / DIRNAME / f'{name}.png'
    spec = plate_spec(b)
    sketch = png.with_suffix('.sketch.png')
    guide, layout, shown = draw_plate(spec, b, project, sketch)

    sources = {n: Path(views[n]) for n in (truth, f'{b.location}-View-Opposite') if n in views}  # no plate: an edit copies its framing
    images = {n: _open(path) for n, path in sources.items()}
    info = project.character_info[truth]
    marks, called = plate_prompt.landmarks(b.anchors, info.get('room_vocabulary')), plate_prompt.names(b.anchors)
    seen = {n: _named({i: at.words for i, at in shown.get(n, {}).items()}, called) for n in images}
    view = spec['views'][0]
    (x, y, z), (tx, ty, tz) = view['position_m'], view['target_m']
    run = math.hypot(tx - x, ty - y)
    horizon = plate_prompt.horizon_at(tz - z, run, _scale_fov(view['hfov_degrees'], PLATE_GATE[1] / PLATE_GATE[0]))
    place = plate_prompt.place(
        b.location, plate_prompt.atmosphere(info.get('room_vocabulary')) or info.get('setting') or '',
        plate_prompt.camera_words(z, tz - z, run, horizon), _named({i: at.words for i, at in layout.items()}, called),
        _named(marks, called), seen, _action_room(b, view))
    boxes = {called[i]: layout[i].box for i in [i for i in layout if i in _standing(b)][:_SIZED]}
    sketch_img, at = _open(sketch), view_openings(b.anchors, spec)
    stage = {called[i]: marks[i] for i in _stage(b) if i in layout}
    berths = {who: (u, v) for who, _, u, v, afloat in _comes(b, spec['views'][0]) if afloat}
    plate = Plate(name, b.location, job.shot, spec['views'][0], info.get('video_visual_desc') or '',
                  source_key(b.location, project), 'blocked', {}, png)

    def draw(first: Image.Image, prompt: str, **kw) -> bytes:  # the prompt numbers the images in this very order
        data = llm.make_image(prompt, refs=[first, *images.values()], aspect_ratio=OUTDOOR_ASPECT, image_size='1K', **kw)
        return data and toned(data, images[truth])

    saved = data = None
    for attempt in range(MAX_EDITS + 1):
        try:
            if attempt:
                data = draw(_open(png), plate_prompt.edit_prompt(place, seen, saved.qa['fix']), temperature=0.25)
            else:  # blocked: paid for, its judge failed
                data = png.read_bytes() if job.plate else draw(_open(guide), plate_prompt.render_prompt(place, seen, _sun(b, info)))
        except Exception as exc:
            logger.error(f'  ❌ {name}: {exc}')
            break
        if not data:
            logger.error(f'  ❌ {name}: empty response')
            break
        saved = saved or plate.save(data)  # paid for: a fatal API error in the judge or the next edit stops the run
        qa = analyze_plate(judge, Image.open(io.BytesIO(data)).convert('RGB'), [(plate_prompt.role(n), i) for n, i in images.items()], sketch_img, place, at, berths, stage,
                           horizon, boxes)
        logger.info(f"  🎬 {name} {f'edit {attempt}' if attempt else 'render'}: {qa['status']} {qa['overall_score']}/10 "
                    f"{'; '.join(qa['issues'][:3])}")
        if saved.status == 'blocked' or (qa['status'] == 'passed', qa['overall_score']) > (False, saved.qa['overall_score']):
            fix = ' '.join(filter(None, [qa['edit_prompt'], qa['regeneration_prompt']])) or '; '.join(qa['issues'])
            saved = dataclasses.replace(plate, status=qa['status'], qa={**{k: qa[k] for k in ('overall_score', 'issues')}, 'fix': fix}).save(data)
        if qa['status'] != 'failed':
            break
    return saved


def _named(by_id: dict[str, str], called: dict[str, str]) -> dict[str, str]:
    return {called.get(i, i): text for i, text in by_id.items()}


def _open(path: Path) -> Image.Image:
    with Image.open(path) as img:
        return img.convert('RGB')


def _comes(b: RoomBlocking, view: dict) -> list[tuple[str, str, float, float, bool]]:
    """(name, what, frame x, frame y, afloat) of the panel's boats and people in this frame, where they will stand."""
    hfov, (w, h) = view['hfov_degrees'], PLATE_GATE
    on = projector(Camera(tuple(view['position_m']), tuple(view['target_m']), hfov, _scale_fov(hfov, h / w)))
    comes = [(v.name, f'a {v.label} {carried_box(v.label)[1]:.0f} m long', (*Spot.of_box(v.box, b.room_m).at(0, 0), 0.0), _afloat(v.box, b.anchors))
             for v in b.boats]
    comes += [(n, 'a person', (*b.poses[n].metres(b.room_m), b.poses[n].floor_m), False) for n in drawn(b)]
    return [(name, what, u, v, afloat) for name, what, point, afloat in comes
            for u, v, z in [on(point)] if z > 0 and 0 <= u < 1 and 0 <= v < 1]


def _standing(b: RoomBlocking) -> set[str]:
    """Ids of what has a size to measure a frame by: no ground, no water, no wall."""
    return {o['id'] for o in b.anchors.get('objects', []) if classify_object(o) != 'patch' and not is_water(o)
            and max(_footprint(o, b.room_m)) <= plate_prompt.BIG_M}


def _stage(b: RoomBlocking) -> list[str]:
    """Ids of what the action stands at: the landmarks under and beside the panel's people, and those its motion names."""
    spots = [m.metres(b.room_m) for n in drawn(b) for m in b.poses[n].members]
    return [o['id'] for o in b.anchors.get('objects', []) if classify_object(o) != 'patch' and not is_water(o)
            and (o['id'] in b.needed or any(gap_m(o, at, b.room_m) < _STAGE_M for at in spots))]


def _afloat(box: dict, anchors: dict) -> bool:
    return any(is_water(o) and within(o, box['x'], box['y']) for o in anchors.get('objects', []))


def _action_room(b: RoomBlocking, view: dict) -> str:
    return '; '.join(f'{what}{", on open water," if afloat else ""} at the {("top", "middle", "bottom")[int(3 * v)]} '
                     f'{("left", "centre", "right")[int(3 * u)]}' for _, what, u, v, afloat in _comes(b, view))


def _sun(b: RoomBlocking, info: dict) -> str:
    (x, y, _), (tx, ty, _) = b.camera.position, b.camera.target
    return sun_line((tx - x, ty - y), info.get('visual_desc') or '', b.anchors.get('sun'), info.get('medium') or 'air') or ''
