"""Plates (AI_PLATES=1): an outdoor place's empty picture for a panel's camera, from that camera or a little behind it,
rendered by `plates` (artist.plate_render) into ref_dir/outdoors and shown in place of the panel's predefined view, under
that view's name."""
import hashlib
import json
import math
import os
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from lib.core.utils import atomic_write, safe_name
from lib.studio.continuity.ledger import area_of, location_anchors
from lib.studio.geometry.views.view_catalog import _OUTDOOR_VIEW_SUFFIXES
from lib.studio.refs.variations import file_sha256

DIRNAME, INDEX = 'outdoors', 'plates.json'
PLATE_VERSION = 3  # bump when plates rendered before are no longer good: they become stale
# A plate this near a panel's camera is its background. Looser limits save 5 plates in 100 and bring back a framing
# that is not the panel's.
NEAR_M, NEAR_DEG, LENS_RATIO = 1.0, 10.0, 1.25


@dataclass(frozen=True)
class Shot:
    """A camera: metres, degrees."""
    position: tuple[float, float, float]
    target: tuple[float, float, float]
    hfov: float

    @property
    def forward(self) -> tuple[float, ...]:
        n = math.dist(self.position, self.target) or 1.0
        return tuple((t - p) / n for p, t in zip(self.position, self.target))

    def near(self, other: 'Shot') -> bool:
        cos = sum(a * b for a, b in zip(self.forward, other.forward))
        return (math.dist(self.position, other.position) <= NEAR_M and cos >= math.cos(math.radians(NEAR_DEG))
                and 1 / LENS_RATIO <= self.hfov / other.hfov <= LENS_RATIO)


@dataclass(frozen=True)
class Plate:
    name: str
    place: str
    shot: Shot       # the panel's camera it was made for
    view: dict       # its own: the render3d view it was drawn from (plate_render.action_camera)
    visual_desc: str
    made_from: str   # source_key when it was rendered
    status: str      # passed | failed | blocked (not judged)
    qa: dict
    png: Path

    def save(self, picture: bytes) -> 'Plate':
        atomic_write(self.png, picture)
        card = {k: v for k, v in asdict(self).items() if k != 'png'}
        atomic_write(self.png.with_suffix('.json'), json.dumps(card, ensure_ascii=False, indent=2))
        return self


def plates_on() -> bool:
    return os.getenv('AI_PLATES') == '1'


def plate_name(place: str, shot: Shot) -> str:
    x, y, z = shot.position
    fx, fy, fz = shot.forward
    return (f'{safe_name(place)}-x{x:.1f}-y{y:.1f}-z{z:.1f}-h{math.degrees(math.atan2(fx, fy)) % 360:.0f}'
            f'-p{math.degrees(math.asin(fz)):.0f}-f{shot.hfov:.0f}')


def source_key(place: str, project) -> str:
    """What a plate is stale without: the place's geometry and its View-Primary picture; '' when either is missing."""
    anchors = location_anchors(place, project.character_info.get)
    truth = project.character_images.get(f'{place}-View-Primary')
    if not anchors or not truth or not Path(truth).exists():
        return ''
    key = json.dumps([PLATE_VERSION, [anchors.get(k) for k in ('room_m', 'room_height_m', 'station_level_m', 'sun')],
                      [{k: v for k, v in o.items() if k != 'notes'} for o in anchors.get('objects', [])]], sort_keys=True)
    return hashlib.sha1(f'{key}{file_sha256(truth)}'.encode()).hexdigest()


def place_plates(place: str, project) -> list[Plate]:
    """The place's plates that are not stale, whatever their QA said."""
    cards = [c for c in sorted((Path(project.ref_dir) / DIRNAME).glob(f'{safe_name(place)}-x*.json'))
             if not c.name.endswith('.scene.json')]  # the sketches' 3D sidecars
    if not cards or not (key := source_key(place, project)):
        return []
    found = ((json.loads(c.read_text(encoding='utf-8')), c.with_suffix('.png')) for c in cards)
    return [Plate(**{**card, 'shot': Shot(**card['shot'])}, png=png) for card, png in found
            if card['place'] == place and card['made_from'] == key and png.exists()]


def shown_plates(place: str, project) -> list[Plate]:
    return [p for p in place_plates(place, project) if p.status == 'passed'] if plates_on() else []


def nearest(plates: list[Plate], shot: Shot) -> Plate | None:
    return min((p for p in plates if p.shot.near(shot)), key=lambda p: math.dist(p.shot.position, shot.position), default=None)


def panel_shot(panel: dict, room_m) -> Shot | None:
    """The camera `positions` saved on the panel."""
    at = [panel.get(f'camera_{k}') for k in ('x', 'y', 'z_m', 'look_x', 'look_y', 'look_z_m', 'hfov')]
    if None in at:
        return None
    (x, y, z, tx, ty, tz, hfov), (w, d) = at, room_m[:2]
    return Shot((x * w, y * d, z), (tx * w, ty * d, tz), hfov)


def panel_plate(panel: dict, place: str, project) -> Plate | None:
    """The plate that shows this panel's background; none for a varied place: plates show the base state."""
    if panel.get('location_variations') or not (plates := shown_plates(place, project)):
        return None
    shot = panel_shot(panel, location_anchors(place, project.character_info.get)['room_m'])
    return shot and nearest(plates, shot)


def write_index(scenes: list[dict], project) -> None:
    """Panel → its plate's picture, for the viewer: the one its render shows, else the nearest the judge failed."""
    index, places = {}, {}
    for scene in scenes:
        for panel in scene.get('panels', []):
            place = area_of((panel.get('location_references') or [''])[0])
            if place not in places:
                places[place] = place_plates(place, project) if place else []
            if panel.get('location_variations') or not places[place] \
                    or not (shot := panel_shot(panel, location_anchors(place, project.character_info.get)['room_m'])):
                continue
            if plate := nearest([p for p in places[place] if p.status == 'passed'], shot) or nearest(places[place], shot):
                index[f"S{scene['scene_id']:03d}_P{panel['panel_index']:02d}"] = os.path.relpath(plate.png, project.output_dir.parent)
    atomic_write(project.output_dir / INDEX, json.dumps(index, indent=2, sort_keys=True))


def with_plate(b, panel: dict, project):
    """The blocking, its location reference the panel's plate when there is one."""
    if getattr(b, 'suffix', None) in _OUTDOOR_VIEW_SUFFIXES and (plate := panel_plate(panel, b.location, project)):
        return replace(b, plate=plate)
    return b
