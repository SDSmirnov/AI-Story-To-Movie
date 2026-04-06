"""AI_SKETCH_TEXTURES (A/B): a room or outdoor panel's blocking sketch painted with its place's view pictures
(render3d.textures), cached beside the plain sketch. The render gets the painted one; the QA judge keeps the plain."""
import functools
import hashlib
import json
import logging
import math
import os
import shutil
from pathlib import Path

from lib.studio.geometry.blocking.blocking_sketch import _RENDER_LOCK, _mark_frame, label
from lib.studio.geometry.blocking.room_model import RoomBlocking
from lib.studio.geometry.blocking.sketch_specs import brought, sketch_spec
from lib.studio.geometry.render3d.factory import get_engine
from lib.studio.geometry.render3d.scene import View
from lib.studio.geometry.render3d.shapes import room_scenes
from lib.studio.geometry.render3d.textures import Picture, Pictures, Seen, frame_layout, layout_of, usable
from lib.studio.geometry.rooms.room_sketch import build_sketch_spec
from lib.studio.geometry.rooms.street_rules import is_water
from lib.studio.geometry.views.view_catalog import _OUTDOOR_VIEW_SUFFIXES, ZOOM_VIEWS
from lib.studio.geometry.views.view_geometry import _VIEW_CAMERA
from lib.studio.refs.plates import Plate, shown_plates, with_plate

logger = logging.getLogger(__name__)

TEXTURE_VERSION = 2  # bump when the painting changes for the same sketch and pictures
STYLES = {'gray': (0.0, 0.6), 'faded': (0.55, 0.65)}  # share of the pictures' colour kept, of their contrast to white
MODES = ('none', *STYLES)
_MOVED_M = 0.3  # a view's camera computed this far from where its saved sketch had it


def texture_mode() -> str:
    mode = os.getenv('AI_SKETCH_TEXTURES', '').strip().lower() or 'none'
    if mode not in MODES:
        _warn_mode(mode)
        return 'none'
    return mode


@functools.cache
def _warn_mode(mode: str) -> None:
    logger.warning(f"  ⚠️  AI_SKETCH_TEXTURES={mode!r} is not one of {', '.join(MODES)}: plain sketches")


def texture_note(image: int = 1, mode: str = '') -> str:
    """What the render is told of a painted sketch."""
    tone = {'gray': 'in grey', 'faded': 'in faded colour'}[mode or texture_mode()]
    return (f"The surfaces of IMAGE {image} carry the location's own pictures {tone}, projected onto its rough blocks: they "
            'show which wall, ground, object and skyline stands where in this frame. Blur, streaks, flat patches, pale '
            'outlines, block edges and the missing colour come from the projection, not from the place: draw the place '
            "sharp, whole and in the full colours of the location reference; the block's camera and shot size stay.")


def textured(b, sketch: Path | None, panel: dict, project, force: bool = False) -> Path | None:
    """The painted sketch of a panel, or `sketch` itself: the switch off, a car, a varied place (its pictures show the
    base state), no usable picture, no engine, or a failure. force: paint a cached one again."""
    mode = texture_mode()
    if mode == 'none' or sketch is None or not isinstance(b, RoomBlocking) or panel.get('location_variations') \
            or not get_engine().available() or not (views := _view_pngs(b, project)):
        return sketch
    b = with_plate(b, panel, project)
    plates = shown_plates(b.location, project)
    path = _path(sketch, b, views | {p.name: str(p.png) for p in plates}, mode)
    with _RENDER_LOCK:  # panel workers share the engine and the cache files
        if path.exists() and not force:
            return path
        try:
            pictures = _place_pictures(b, views, plates)
            if not pictures.pictures:
                return sketch
            _paint(b, pictures, mode, sketch, path)
        except (OSError, RuntimeError, ValueError) as exc:
            logger.warning(f'  ⚠️  Sketch not painted ({label(b)}): {exc}')
            return sketch
    return path


def draw_plate(spec: dict, b: RoomBlocking, project, sketch: Path) -> tuple[Path, dict[str, Seen], dict[str, dict[str, Seen]]]:
    """Draw an empty place (sketch_specs.plate_spec). → (it in its views' tones, Pictures.plain, or `sketch` itself when
    no picture of the place is usable; what lies where in the frame; the same of each view's picture)."""
    scene, painted = room_scenes(spec)[0], sketch.with_suffix('.painted.png')
    with _RENDER_LOCK:
        get_engine().render([(scene, sketch)])
        ids = {o['id'] for o in b.anchors.get('objects', [])}
        holes = frozenset(o['id'] for o in b.anchors.get('objects', []) if o.get('opens') == 'none')
        layout = frame_layout(scene, ids, holes)
        pictures = _place_pictures(b, _view_pngs(b, project), [])
        if not pictures.pictures:
            return sketch, layout, {}
        pictures.plain(scene, holes).save(painted)
    return painted, layout, {p.name: layout_of(p.names, p.owner, ids) for p in pictures.pictures}


def _place_pictures(b: RoomBlocking, views: dict[str, str], plates: list[Plate]) -> Pictures:
    return _pictures(json.dumps(b.anchors, sort_keys=True), b.suffix in _OUTDOOR_VIEW_SUFFIXES,
                     tuple((name, png, _stamp(png)) for name, png in views.items()),
                     tuple((p.name, str(p.png), _stamp(p.png), json.dumps(p.view)) for p in plates))


def _view_pngs(b: RoomBlocking, project) -> dict[str, str]:
    """View name → PNG of the place's rendered views, truth first; no zoom (a crop of its parent), none
    flagged stale, none that spent its QA attempts without passing."""
    return {name: str(png) for suffix in _VIEW_CAMERA if suffix not in ZOOM_VIEWS
            and (png := project.character_images.get(name := f'{b.location}-{suffix}'))
            and not (info := project.character_info.get(name) or {}).get('needs_regenerate')
            and (info.get('qa') or {}).get('status') != 'accepted'}


def _stamp(png) -> tuple[int, int]:
    stat = os.stat(png)
    return stat.st_mtime_ns, stat.st_size


def _path(sketch: Path, b: RoomBlocking, views: dict[str, str], mode: str) -> Path:
    key = json.dumps([TEXTURE_VERSION, b.anchors, [(name, _stamp(png)) for name, png in views.items()]], sort_keys=True)
    return sketch.with_name(f'{sketch.stem}--{mode}-{hashlib.sha1(key.encode()).hexdigest()[:12]}.png')


@functools.lru_cache(maxsize=2)  # a scene cuts between two places; a place's pictures are some 100 MB
def _pictures(anchors: str, outdoor: bool, views: tuple, plates: tuple = ()) -> Pictures:
    water = frozenset(o.get('id') for o in json.loads(anchors).get('objects', []) if is_water(o))
    spec = build_sketch_spec(json.loads(anchors), [name for name, *_ in views], {}, outdoor=outdoor)
    scenes = room_scenes({**spec, 'outdoor': outdoor, 'views': [*spec['views'], *(json.loads(view) for *_, view in plates)]})
    views += tuple(plate[:3] for plate in plates)
    moved = {name: 'its camera has moved since its sketch was saved; re-render it' for (name, png, _), scene in zip(views, scenes)
             if _moved(png, scene.view)}
    kept, dropped = usable([Picture.load(name, png, scene) for (name, png, _), scene in zip(views, scenes) if name not in moved])
    for name, why in {**moved, **dropped}.items():
        logger.warning(f'  ⚠️  {name} paints no sketch: {why}')
    return Pictures(kept, water)


def _moved(png: str, view: View) -> bool:
    """The view's saved sketch had another camera, so its picture shows the place from there; one redrawn since hides it."""
    sidecar = Path(png).with_suffix('.sketch.scene.json')
    if not sidecar.exists():
        return False
    saved = json.loads(sidecar.read_text(encoding='utf-8'))['view']
    return max(math.dist(saved['position'], view.position), math.dist(saved['target'], view.target)) > _MOVED_M


def _paint(b: RoomBlocking, pictures: Pictures, mode: str, sketch: Path, path: Path) -> None:
    spec = sketch_spec(b)
    people = tuple(f"{m['id']}-" for m in spec['views'][0]['mannequins'])
    staged = brought(b)

    def is_place(mesh):
        return mesh.group not in staged if mesh.group else not mesh.name.startswith(people)

    tmp = path.with_name(f'{path.stem}.{os.getpid()}.tmp.png')
    pictures.paint(room_scenes(spec)[0], is_place, b.plate.name if b.plate else f'{b.location}-{b.suffix}', *STYLES[mode]).save(tmp)
    if band := spec['views'][0].get('frame_width_px'):
        _mark_frame(tmp, band)
    if (sidecar := sketch.with_suffix('.scene.json')).exists():  # the viewer's 3D scene
        shutil.copyfile(sidecar, path.with_suffix('.scene.json'))
    tmp.replace(path)
    logger.info(f'  🎨 Sketch painted {mode}: {label(b)}')
