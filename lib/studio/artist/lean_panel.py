"""AI_PANEL_PROMPT=lean: a panel's image prompt in tagged blocks, the panel first, without what one panel does not use
or what its blocking contradicts."""
import re

from lib.core.prompts import BODY_AS_CARD, NO_LABEL_TEXT
from lib.studio.geometry.blocking.annotation import _HEADER_LINE
from lib.studio.geometry.blocking.blocking import scale_of

# 'Screenplay' covers a setting's 'Screenplay instructions' (Billionaire: seats under a wrong name); 'Composition
# Style' is stylist's camera_style, 'cinematic_fpov' everywhere: a first-person camera; 'Special Instructions' asks
# every shot for a shallow focus; the colour signatures are by kind of place, modern: neon over an 1881 desert
LEAN_DROP = ('Grid Layout', 'Protagonist', 'Screenplay', 'Composition Style', 'Special Instructions',
             'Location Color Signatures')
# the blocking block states scale, lens, frame sides and camera: these restate them otherwise (Camera Grammar's
# eyeline height and power cropping, Composition Rules' rule of thirds)
LEAN_DROP_BLOCKED = ('Spatial Language Protocol', 'Shot-Scale Palette', 'Camera Grammar', 'Composition Rules',
                     'Visual Consistency')
_SCALE_SECTIONS = {'Extreme Close-Up': ('ECU',), 'Foreground Faces': ('ECU', 'CU', 'MCU')}  # heading → its scales
# image-stage lines a single panel overrides: FORMAT is the 9-panel grid, RESOLUTION the grid's master size
LEAN_DROP_LINES = ('FORMAT', 'RESOLUTION', 'ASPECT_RATIO', 'PANEL_GRID')
LEAN_DROP_LINES_BLOCKED = ('CAMERA', 'LENS')  # a lens set and camera body against the block's computed lens
# source quotes (lettering for an image model), 'Magic systems: None', what <rules> and <light> say, document titles
_NOISE = re.compile(r'(?m)^(?:- \*\*(?:Evidence\*\*:|NO TEXT CAPTIONS|Lighting\*\*: volumetric rim|Color grade\*\*: location-keyed).*'
                    r'|\s*- [\w ]+: None\.?|# .*)(?:\n|\Z)')
_EMPTY_SECTION = re.compile(r'(?m)^## [^\n]*\n\s*(?=^## |\Z)')

_BLOCKED = re.compile(r'(?m)^(?:ROOM|VEHICLE) BLOCKING')
_NAMED_PLACE = re.compile(r'[;.]\s+(?=[A-Z][\w-]*: )')  # 'Box-Canyon: harsh sun; Boulders: open shade'
_LIGHT_LINE = re.compile(r'(?m)^LIGHT: (.*)$')
_AIMED_SUN = re.compile(r'(?=.*\b(?:sun|shadows)\b).*\b(?:left|right|behind|ahead|camera)\b', re.I)
# 'deep focus', which no blocking line states; a rack focus is the clip's
_FOCUS = re.compile(r'[^,;.]*\b(?:focus|depth of field|bokeh)\b[^,;.]*', re.I)
_ROLE = re.compile(r'↑?\s*(?:IMAGE \d+ — )?([A-Z][A-Z —-]*[A-Z])\s*(?::|—)?\s*')
_INTRO = ('Each image is followed by its note; IMAGE n is attachment n. A note says what to take from its image; '
          'the pose, backdrop and studio light of a reference are not the panel\'s.')


def lean_preamble(preamble: str, blocked: bool, scale: str = '') -> str:
    """The style, imagery or setting text a single panel uses; no scale: every close-up section stays."""
    drop = LEAN_DROP + (LEAN_DROP_BLOCKED if blocked else ()) \
        + tuple(h for h, scales in _SCALE_SECTIONS.items() if scale and scale not in scales)
    text = ''.join(p for p in re.split(r'(?m)^(?=## )', preamble) if not p.startswith(tuple(f'## {h}' for h in drop)))
    keys = LEAN_DROP_LINES + (LEAN_DROP_LINES_BLOCKED if blocked else ())
    text = _NOISE.sub('', re.sub(rf"(?m)^\s*(?:{'|'.join(keys)}):.*\n?", '', text))
    return re.sub(r'\n{3,}', '\n\n', _EMPTY_SECTION.sub('', text)).strip()


def of_place(text: str, place: str) -> str:
    """A scene master's sentence for the panel's place, when it has one per place, named."""
    own = [p for p in _NAMED_PLACE.split(text) if p.startswith(f'{place}: ')]
    return '; '.join(own) or text


def _one_name(text: str, actors: list[dict], far: set[str]) -> str:
    """Each drawn person under their reference's name, as <attachments> has them; two who share a reference keep their own."""
    refs = {a.get('name'): a.get('visual_ref') for a in actors if a.get('in_frame') and a.get('name') not in far}
    taken = [ref or name for name, ref in refs.items()]
    own = {name: ref for name, ref in refs.items() if name and ref and taken.count(ref) == 1}
    names = '|'.join(map(re.escape, own))
    return re.sub(rf'(?<![\w-])(?:{names})(?![\w-])', lambda m: own[m[0]], text) if own else text


def _unaimed(light: str) -> str:
    """light without the clauses that say where the sun stands or its shadows fall: the block's SUN line does."""
    return ' '.join(c for c in re.split(r'(?<=[,;.])\s+', light) if not _AIMED_SUN.search(c)).rstrip(' ,;')


def block(tag: str, text: str) -> str:
    return f'<{tag}>\n{text.strip()}\n</{tag}>' if text.strip() else ''


def lean_prompt(scene: dict, panel: dict, prompts: dict, *, task: str, facts: str, actors: str, visual: str,
                disposition: str, context: str) -> str:
    """facts: the scene's detour and physics lines; context: the blocking, else the anchors and far figures."""
    state = panel.get('state') or {}
    place = state.get('place') or scene['location']
    blocked = bool(_BLOCKED.search(context))
    lighting = of_place(scene.get('lighting_master') or '', place)
    if blocked and _LIGHT_LINE.search(visual):  # the camera is the block's, the panel's light the LIGHT line
        header, _, rest = visual.strip().partition('\n')
        visual = rest if _HEADER_LINE.search(header) else visual
        if 'SUN:' in context:
            lighting = _unaimed(lighting)
            visual = _LIGHT_LINE.sub(lambda m: f'LIGHT: {_unaimed(m[1])}', visual)
        focus = [m[0].strip() for m in _FOCUS.finditer(panel.get('lights_and_camera') or '') if 'rack' not in m[0].lower()]
        light = '\n'.join(filter(None, [lighting, ', '.join(focus)]))
    else:
        light = '\n'.join(filter(None, [of_place(scene.get('camera_master') or '', place), lighting,
                                        panel.get('lights_and_camera')]))
    scale = {'MACRO': 'ECU', 'HANDS': 'ECU'}.get(
        ((panel.get('drama_requirements') or {}).get('shot_scale') or '').upper(), scale_of(panel))
    far = {f['name'] for f in panel.get('far_refs') or []}
    mood = f"Mood: {panel['emotional_beat']}" if panel.get('emotional_beat') else ''
    body = '\n\n'.join(filter(None, [
        block('panel', '\n'.join(filter(None, [
            f'Location: {place}', facts, f'Actors: {actors}' if actors else '', f'Visual: {visual}', disposition, mood]))),
        block('light', light), block('blocking' if blocked else 'place', context)]))
    look = lean_preamble(f"{prompts.get('style', '')}\n\n{prompts.get('imagery', '')}", blocked, scale)
    return '\n\n'.join(filter(None, [
        block('task', task),
        _one_name(body, state.get('actors') or [], far),
        block('rules', 'Every person keeps the face, hair, clothing and body proportions of their reference image.\n'
                       f'{BODY_AS_CARD}\nNo captions, text overlays, watermarks, tears or spitting.\n{NO_LABEL_TEXT}'),
        block('style', look),
        block('setting', lean_preamble(prompts.get('setting', ''), blocked, scale))]))


def attachments(refs: list) -> list:
    """The image parts of a render, each image followed by its numbered note; a text before an image joins its note, a
    '# ' library heading is replaced by the block's own, any other text closes the block as its instructions."""
    out, head, steps, n = [f'<attachments>\n{_INTRO}'], '', [], 0
    for i, item in enumerate(refs):
        if not isinstance(item, str):
            out.append(item)
            n += 1
        elif i and not isinstance(refs[i - 1], str):
            role = _ROLE.match(item)
            label = f' role="{role[1].lower()}"' if role else ''
            out.append(f'<attachment n="{n}"{label}>\n{head}{item[role.end():] if role else item}'.rstrip() + '\n</attachment>')
            head = ''
        elif item.startswith('# '):
            continue
        elif i + 1 < len(refs) and not isinstance(refs[i + 1], str):
            head = item
        else:
            steps.append(item)
    return [*out, *(block('instructions', s) for s in steps), '</attachments>'] if n else refs
