"""A prop in someone's hand: its kind and size, how the words hold it, the arm and the mesh that show it."""
import re
from typing import NamedTuple

from lib.core.utils import ANCHOR
from lib.studio.geometry.render3d.mesh_prims import _limb_geom

_KINDS = (  # a two-word name's last kind wins: 'Lighter-Gun' is a lighter, listed first
    ('small', 0.09, r'lighter|match|cigar(?:ette|illo)?|(?:smart)?phone|telephone|handset|radio|walkie-talkie|glass|goblet|cup|mug|'
                    r'bottle|flask|vial|key|pen|pencil|chalk|wallet|microphone|mic|remote|grenade|shurikens?|torchlight|flashlight'),
    ('long gun', 1.1, r'rifle|shotgun|carbine|musket|machine-gun|submachine-gun|crossbow'),
    ('pistol', 0.28, r'revolver|pistol|handgun|magnum|colt|derringer|gun'),
    ('blade', 0.28, r'knife|dagger|scissors|scalpel|razor|sickle|kusarigama'),
    ('pole', 0.75, r'sword|katana|sab(?:er|re)|machete|hatchet|axe|hammer|wrench|baton|tonfa|tanz?e|tanjo|torch|flambeau|poker|umbrella'),
    ('pole', 0.9, r'crowbar|cane|bat|club|stick|pipe|sledgehammer|crutch|rod'),
    ('pole', 1.5, r'spear|staff|pole|lance|harpoon|shovel|spade|broom|rake|pitchfork|oar'),
)
_KINDS = tuple((kind, length, re.compile(rf'(?<![a-z])(?:{words})(?![a-z])', re.I)) for kind, length, words in _KINDS)
_STATED_LENGTH = re.compile(r'\boverall length\D{0,20}(\d+)\s*cm', re.I)
_GUN_PARTS = re.compile(r'\b(?:muzzle|barrel|receiver|trigger)\b', re.I)
_LONG_CM = 40  # a thing this long shows in a hand whatever it is

_LOW = re.compile(r'\b(?:low|lowered|lowers|hanging|hangs|downward|straight down|at (?:his|her|their) (?:side|thigh))\b', re.I)
_AT_FACE = re.compile(r"\b(?:at|to|against)\s+(?:[\w'’-]+\s+){0,2}(?:cheek|eyes?|lips|mouth|ear|shoulder|jaw)\b", re.I)
_CHEST = re.compile(r'\bchest(?:[- ]height)?\b', re.I)
_AIMED = re.compile(r'\b(?:aim\w*|point(?:ed|ing|s)?|level(?:l?ed|s)|trained|extend\w*|brac(?:ed|ing)|brandish\w*|thrust(?:ing)? forward)\b', re.I)
_AIM_TARGET = re.compile(r'\b(aim\w*|pointed|pointing|level(?:l?ed)|trained)\s+(?:\w+\s+)?(?:at|on)\b[^,;]*', re.I)  # 'aimed at his chest'
_RAISED = re.compile(r"\b(?:rais\w+|lift\w*|high|held up|overhead|aloft|above (?:his|her|their) (?:head|shoulder))\b", re.I)
_LEFT = re.compile(r'\bleft (?:hand|fist|palm|fingers)\b', re.I)
_BOTH = re.compile(r'\b(?:both|two) (?:hands|fists)\b', re.I)


_WHICH = re.compile(rf"{_LEFT.pattern}|{_LEFT.pattern.replace('left', 'right')}|{_BOTH.pattern}", re.I)


class Held(NamedTuple):
    kind: str
    length_m: float
    how: str  # one of prompts.HOLDS
    left: bool = False
    both: bool = False


EMPTY_HANDS = Held('hands', 0.0, 'chest', both=True)


def shape(name: str, card: str = '') -> tuple[str, float] | None:
    """(kind, length in metres) of a prop a hand holds, by its name, else by a long thing's card; None: not drawn."""
    stated = int(m[1]) / 100 if (m := _STATED_LENGTH.search(card)) else 0.0
    for kind, length, words in _KINDS:
        if words.search(name):
            return kind, stated if length / 2 <= stated <= length * 2 else length
    return ('long gun' if _GUN_PARTS.search(card) else 'pole', stated) if _LONG_CM <= stated * 100 <= 200 else None


def how(text: str) -> str:
    """Where the words hold a prop, not where they aim it nor the place they name; 'low' for an arm at rest."""
    text = _AIM_TARGET.sub(r'\1', ANCHOR.sub('', text))
    return next((at for at, words in (('low', _LOW), ('face', _AT_FACE), ('chest', _CHEST), ('aimed', _AIMED), ('raised', _RAISED))
                 if words.search(text)), 'low')


def names_hand(text: str) -> bool:
    """The words say which hand."""
    return bool(_WHICH.search(text))


def in_hand(name: str, text: str, card: str = '', hold: str = '', hand: str = '') -> Held | None:
    """A prop in a hand, held as stated (`hold`, `hand`), else as the words say."""
    if not (of := shape(name, card)):
        return None
    left, both = (hand == 'left', hand == 'both') if hand else (bool(_LEFT.search(text)), bool(_BOTH.search(text)))
    return Held(*of, hold or how(text), left, both)


def grip(h: Held, posture: str, joints: dict, head_z: float) -> tuple[tuple, tuple]:
    """(hand, unit direction of the prop from it) in the body's frame, for the right side; +y ahead."""
    sx, sy, sz = joints['shoulder']
    at = h.how
    if posture in ('lying', 'crawling'):
        if at == 'low':
            return joints['wrist'], (0.0, 1.0, 0.0)
        return (sx, sy + 0.12, sz + 0.45), (0.0, 0.35, 0.94)
    if at == 'raised':
        return (sx + 0.06, sy + 0.10, sz + 0.50), (0.0, 0.3, 0.95) if h.kind == 'pistol' else (0.0, -0.3, 0.95)
    if at == 'face' and h.kind == 'long gun':  # a rifle at the cheek
        return (0.09, sy + 0.24, head_z - 0.08), (0.0, 1.0, 0.0)
    if at == 'aimed':
        return (sx - 0.09, sy + (0.24 if h.kind == 'long gun' else 0.52), sz - 0.05), (0.0, 1.0, 0.0)
    if at == 'face':
        return (0.05, sy + 0.17, head_z - 0.09), (0.0, 0.6, 0.8)
    if at == 'chest':
        return (sx - 0.08, sy + 0.34, sz - 0.18), (0.0, 0.5, 0.87)
    if h.kind == 'long gun':  # across the body
        return (sx - 0.02, sy + 0.24, sz - (0.42 if posture == 'standing' else 0.25)), (-0.85, 0.25, 0.46)
    if posture == 'standing':
        return joints['wrist'], (0.0, 0.45, -0.89)
    return joints['wrist'], (-0.6, 0.72, 0.35)  # over the knees


def _along(p, direction, metres: float) -> tuple:
    return tuple(a + d * metres for a, d in zip(p, direction))


def second_hand(h: Held, hand: tuple, direction: tuple) -> tuple | None:
    """Where the other hand holds it, None for a one-hand prop."""
    if h.kind == 'hands':
        return -hand[0], *hand[1:]
    if h.kind == 'long gun':
        return _along(hand, direction, 0.36)
    return _along(hand, direction, 0.12) if h.both else None


def middle(h: Held, hand: tuple, direction: tuple) -> tuple:
    return _along(hand, direction, h.length_m * (0.35 if h.kind in ('long gun', 'pole') else 0.5))


def meshes(h: Held, hand: tuple, direction: tuple):
    """(name, verts, faces) of the prop, thicker than life: it reads at a figure's size."""
    def limb(name, start, end, r0, r1):
        return name, *_limb_geom(_along(hand, direction, start), _along(hand, direction, end), r0, r1)

    if h.kind == 'hands':
        return []
    if h.kind == 'small':
        return [limb('prop', -h.length_m / 2, h.length_m / 2, 0.022, 0.022)]
    if h.kind == 'blade':
        return [limb('prop', -0.05, 0.07, 0.016, 0.016), limb('prop-end', 0.07, h.length_m - 0.05, 0.015, 0.004)]
    if h.kind == 'pistol':
        down = (0.0, -direction[2], direction[1]) if direction[2] else (0.0, 0.0, 1.0)
        return [limb('prop', -0.03, h.length_m - 0.03, 0.021, 0.015),
                ('prop-end', *_limb_geom(hand, tuple(p - 0.1 * d for p, d in zip(hand, down)), 0.018, 0.018))]
    if h.kind == 'long gun':
        return [limb('prop', -0.3, h.length_m * 0.35, 0.034, 0.026), limb('prop-end', h.length_m * 0.35, h.length_m - 0.3, 0.017, 0.014)]
    return [limb('prop', -0.15 * h.length_m, 0.85 * h.length_m, 0.018, 0.018)]
