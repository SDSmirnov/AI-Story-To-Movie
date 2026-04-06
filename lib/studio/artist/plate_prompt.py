"""The words of a plate (plate_render): which image is what and for what, each landmark once, where it stands in this frame
and in the place's own pictures."""
import math
import re

from lib.core.prompts import NO_LABEL_TEXT
from lib.studio.geometry.positions.room_solids import _footprint
from lib.studio.geometry.rooms.room_models import classify_object

BIG_M = 8.0  # ground, water or a wall: its text names what stands on it, a second time
_FROM_END = re.compile(r'(?: whose foot is)?(?: at)?(?: about| roughly)? [\d.,–-]+ m from the near end', re.I)
_NOISE = re.compile(r'\b(?:near|far) end\b|\bcamera\b|\bno boat\b|_|`', re.I)

LAYOUT = 'layout-sketch'
_SKETCH = ('the camera of the photograph: horizon, and where, how large and how high each landmark is; the dark opening is the way in',
           'its flat tones, lines and the shape of its blocks: a rough model')
_VIEW = ('the place itself: the true shape, proportions, material, colour and cracks of each landmark, the light',
         'its camera and framing, where things stand in it')
_EDITED = ('the photograph to edit: its camera, and all the edit does not name', '')


def _words(text: str) -> set[str]:
    return {w for w in re.split(r'[^a-z]+', text.lower()) if len(w) > 2}


def _clean(text: str, others: set[str]) -> str:
    """A landmark's description less its distances, its door and, by `others`, the clauses about other landmarks: a wall 'with
    a broad cave opening' beside the cave's own entry gave the place two caves."""
    sentences = []
    for sentence in re.split(r'(?<=\.)\s+(?=[A-Z])', text.strip().rstrip('.')):
        if sentence.lower().startswith('door mechanism'):
            continue
        clauses = [_FROM_END.sub('', c).strip(' ,;:.') for c in re.split(r'(?<=[,;:])\s+', sentence)]
        if kept := [c for c in clauses if c and not _NOISE.search(c) and not _words(c) & others]:
            sentences.append(', '.join(kept))
    return '. '.join(s[0].upper() + s[1:] for s in sentences)


def names(anchors: dict) -> dict[str, str]:
    """Each object's id → what the image model is told it is called: less the words of the place's openings, for a 'cave arch
    rock pillar' was drawn with a cave of its own."""
    taken, ids = _opening_words(anchors), [o['id'] for o in anchors.get('objects', [])]
    holes = {o['id'] for o in anchors.get('objects', []) if o.get('opens') == 'none'}
    short = {i: i.replace('-', ' ') if i in holes else _less(i.replace('-', ' '), taken) for i in ids}
    return {i: s if s and list(short.values()).count(s) == 1 else i.replace('-', ' ') for i, s in short.items()}


def _opening_words(anchors: dict) -> set[str]:
    return set().union(*(_words(f"{o['id']} {o.get('label') or ''}") for o in anchors.get('objects', []) if o.get('opens') == 'none'))


def _less(text: str, words: set[str]) -> str:
    return ' '.join(w for w in text.split() if not _words(w) & words)


def landmarks(anchors: dict, vocabulary: list[dict] | None) -> dict[str, str]:
    """Each object's id → what it is, from its vocabulary entry, else its name and shape."""
    says = {p.get('id'): p.get('description') or '' for p in vocabulary or []}
    objects = anchors.get('objects', [])
    big = {o['id'] for o in objects if classify_object(o) == 'patch' or max(_footprint(o, anchors['room_m'])) > BIG_M}
    small = set().union(*(_words(o['id']) for o in objects if o['id'] not in big))
    out, called, taken = {}, names(anchors), _opening_words(anchors)
    for o in objects:
        label = o.get('label') or o['id'].replace('-', ' ')
        own = _words(f"{o['id']} {label}")
        out[o['id']] = _clean(says.get(o['id']) or '', small - own if o['id'] in big else set()) \
            or ', '.join(filter(None, [called[o['id']], _less((o.get('custom_shape') or {}).get('shape') or '', taken)]))
    return out


def role(view: str) -> str:
    return f"view-{view.rsplit('-View-', 1)[-1].lower()}"


def _image(n: int, name: str, use: str, ignore: str, shows: dict[str, str] | None) -> str:
    seen = '' if shows is None else '\n'.join(f'  {i}: {where}' for i, where in shows.items()) or '  none of the landmarks'
    return f'<image n="{n}" role="{name}" use="{use}"' + (f' ignore="{ignore}"' if ignore else '') + (f'>\n{seen}\n</image>' if seen else '/>')


def images(first: tuple, views: dict[str, dict[str, str]]) -> str:
    """The attached images in their order. first: (role, use, ignore); views: view name → landmark → where it is there."""
    return '\n'.join(['<images>', _image(1, *first, None),
                      *(_image(n, role(v), *_VIEW, seen) for n, (v, seen) in enumerate(views.items(), 2)), '</images>'])


def horizon_at(target_up: float, run: float, vfov: float) -> float:
    """Where a level horizon crosses the frame, 0 top, 1 bottom, for a camera aimed target_up over run."""
    return 0.5 + target_up / run / math.tan(math.radians(vfov) / 2) / 2


def camera_words(height: float, target_up: float, run: float, horizon: float) -> str:
    tilt = math.degrees(math.atan2(target_up, run))
    aim = 'level' if abs(tilt) < 2 else f"tilted {abs(tilt):.0f}° {'up' if tilt > 0 else 'down'}"
    line = 'above the frame: no sky and no horizon in the picture' if horizon < 0 else 'below the frame' if horizon > 1 else f'at y {horizon:.0%}'
    return f'{height:.1f} m above the water or the ground, {aim}; the horizon is {line}'


def atmosphere(vocabulary: list[dict] | None) -> str:
    return ' '.join(_clean(p.get('description') or '', set()) for p in vocabulary or [] if p.get('kind') == 'room-wide')


def place(name: str, air: str, camera: str, layout: dict[str, str], marks: dict[str, str], views: dict[str, dict[str, str]], room: str) -> str:
    """What stands in this frame, for the render and the judge alike."""
    def seen_in(i: str) -> str:
        return ', '.join(role(v) for v, seen in views.items() if i in seen) or 'no image'
    absent = [i for i in dict.fromkeys(i for seen in views.values() for i in seen) if i not in layout]
    return '\n'.join(filter(None, [
        f'<place name="{name}">{air}</place>',
        f'<camera>{camera}</camera>',
        '<landmarks note="this frame, the largest first; exactly one of each">',
        *(f'<landmark name="{i}" where="{where}" true_look_in="{seen_in(i)}">{marks.get(i, "")}</landmark>'
          for i, where in layout.items()),
        '</landmarks>',
        absent and f'<out_of_frame>{", ".join(absent)}</out_of_frame>',
        room and f'<keep_clear note="empty now, in full view, for what comes later">{room}</keep_clear>',
    ]))


_RULES = ('<rules>\nEach landmark is the one the place\'s own images show, walked round to this camera: same outline and proportions, '
          'same material and colour. One that no image shows is as its words say.\nNothing is there twice, and nothing that is not '
          'listed: no second cave, arch, stair or wall of cut stone.\nEmpty: no people, no animals, no boats or vehicles. One photograph, '
          f'one camera, natural light.\n{NO_LABEL_TEXT}\n</rules>')


def render_prompt(place_xml: str, views: dict[str, dict[str, str]], sun: str) -> str:
    return '\n'.join(filter(None, [
        '<task>Photograph an empty film location from a new camera. The layout sketch says where everything stands, the views of the '
        'place what it looks like.</task>', images((LAYOUT, *_SKETCH), views), place_xml, sun and f'<light>{sun}</light>', _RULES]))


def edit_prompt(place_xml: str, views: dict[str, dict[str, str]], fix: str) -> str:
    return '\n'.join([
        '<task>Edit image 1, a photograph of an empty film location, so that it shows the very place of the other images from its own '
        'camera. Zoom out or in, add, remove, move or reshape what the edit names; keep the rest.</task>',
        images(('photograph', *_EDITED), views), f'<edit>{fix}</edit>', place_xml, _RULES])
