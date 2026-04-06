"""Who holds, wears or looks at a thing."""
import re

from lib.core.prompts import HOLDS
from lib.studio.geometry.blocking.blocking import SCREEN_DEVICE
from lib.studio.geometry.positions.people_names import _name_ref, persons_named

BODY_WORDS = r"pockets?|pouch(?:es)?|vest|belt|holster|chest|breast|jacket|shirt|coat|harness"
BODY_WORN = re.compile(rf"\b(?:{BODY_WORDS})\b", re.I)

_HAND = r"(?:hands?|fists?|grip|fingers?|arms|palms?)(?![\w-])"
_BODY = (r"(?:wrists?|neck|hair|updo|bun|braid|head|ears?|earlobes?|cheek|lapels?|cuffs?|frame|shoulders?|hips?|"
         r"thighs?|waist|lap|"
         rf"{BODY_WORDS})(?![\w-])")
# "beside X's limp hand", "10cm from X's hands": near the hand, not in it; "hangs from X's hand" is held
_NEAR = ''.join(f'(?<!{w} )(?<!{w} the )' for w in (
    'beside', 'near', 'next to', 'close to', 'clear of', 'inches from', 'm from', 'away from', 'passed from', 'taken from',
    'below', 'beneath', 'toward', 'towards'))
_KEPT = (r"(?:held|gripped|clutched|grasped|worn|carried|clasped|clenched|clamped|crumpled|crushed|compressed|"
         r"flattened|pressed|lowered|wedged|hugged|clipped|fastened|strapped|pinned|slung|holstered)")
_ON = r"\b(?:in|on|under|inside|into|onto|around|about|over|across|against)\s+(?:both\s+)?"
_GAP = r"(?:(?!(?:of|and|at|to|by|from|on|in)\b)[\w-]+\s+){0,4}"
_MANNER = r"(?:(?!(?:aimed|pointed|leveled|\w+ing)\b)[\w-]+\s+){0,3}"  # 'held pointing at X's chest': in another's hand


def _in_hand(who: str) -> str:
    """The ways a text puts a thing in the person's hands; `who`: a pattern of the name. A cup stands 'between X's
    hands', a cigarette is held 'between X's fingers'."""
    its = rf"{who}['’]s?\s+{_GAP}"
    return '|'.join((
        rf"{_NEAR}{its}fingers?\b",
        rf"{_NEAR}(?<!between )(?<!between the ){its}{_HAND}",  # gripped by X's left hand
        rf"\b{_KEPT}\s+{_MANNER}between\s+(?:the\s+)?{its}{_HAND}",
        rf"\b(?:planted|braced)\b[^,;]*\sbeneath\s+{its}{_HAND}",  # a cane
        rf"{_ON}(?:the[- ])?{who}\s+{_GAP}{_HAND}",             # in X right hand
        rf"{_ON}{_GAP}{_HAND}\s+of\s+(?:the\s+)?{who}(?![\w-])",
        rf"\b(?:held|gripped|clutched|grasped|worn|carried)\s+(?:[\w-]+\s+){{0,3}}(?:by|on)\s+(?:the\s+)?{who}(?![\w-])"))


def _on_body(who: str) -> str:
    """The ways a text puts a thing on the person's body or in their clothes."""
    its = rf"{who}(?:['’]s?)?\s+{_GAP}"
    return '|'.join((
        rf"(?<!lying ){_ON}(?:the[- ])?{its}{_BODY}",  # a motorcycle lying across X's thigh is not X's
        rf"{_ON}{_GAP}{_BODY}\s+of\s+(?:the\s+)?{who}(?![\w-])",
        rf"\b(?:pocket|interior)\s+(?:[\w-]+\s+){{0,5}}of\s+(?:the\s+)?{its}{_BODY}",
        rf"\b(?:at|to|behind)\s+{its}ears?\b",
        rf"\b{_KEPT}\s+{_MANNER}(?:at|to|between|in\s+front\s+of|ahead\s+of)\s+(?:the\s+)?{its}{_BODY}"))


def _full(name: str) -> str:
    """The whole name, its words joined by hyphens or spaces: 'Stanton Frelaine' is Stanton-Frelaine."""
    return rf"(?<![\w-]){'[- ]'.join(map(re.escape, re.split('[- ]+', name.lower())))}"


def text_holder(text: str, names) -> str | None:
    """Who of `names` the text has holding or wearing the thing. A full name goes before a word of one, which others
    share ('Foil-Duelist' is no 'Saber-Duelist'); a hand before a body it touches ('in Ann's hand against Bob's
    chest'); then who is named first."""
    text = text.lower()
    names = [n for n in names if any(w in text for w in re.split('[- ]+', n.lower()))]
    for ref in (_full, _name_ref):
        for where in (_in_hand, _on_body):
            if found := [(m.start(), n) for n in names if (m := re.search(where(ref(n)), text))]:
                return min(found)[1]
    return None


def stated_in_hand(prop: dict | None) -> bool:
    """The state says a hand has it (state `held`, a `hold`), whatever its position names: 'Club at X's right hip'."""
    return (prop or {}).get('state') == 'held' and (prop or {}).get('hold') in HOLDS


_TARGET = re.compile(r'\b(?:aim\w*|point\w*|level\w*|trained|toward|towards|near|beside|next to|from)\b[^,;]*', re.I)


def _stated_holder(state: dict, prop: dict) -> str | None:
    """Whose hand a prop stated in one is in, where its position names no hand: the person whose body it is at, not one it
    is aimed at or near; else the only one whose pose speaks of it."""
    text, names = _TARGET.sub('', prop.get('position') or '').lower(), [a['name'] for a in state.get('actors') or [] if a.get('name')]
    for ref in (_full, _name_ref):
        if at := [(m.start(), n) for n in names if (m := re.search(rf"{ref(n)}['’]s?\s+{_GAP}(?:{_BODY}|sides?\b)", text))]:
            return min(at)[1]
    word = re.compile(rf"(?<![\w-]){re.escape(prop['name'])}(?![\w-])", re.I)
    told = [a['name'] for a in state.get('actors') or [] if a.get('name') and word.search(a.get('pose') or '')]
    return told[0] if len(told) == 1 else None


def prop_holder(state: dict, prop: str, field: str = 'position') -> str | None:
    """The actor who holds or wears this prop by its state position: a look at a dress someone wears is a look at them."""
    item = next((p for p in state.get('props') or [] if p.get('name') == prop), None)
    found = text_holder(str((item or {}).get(field) or ''), [a['name'] for a in state.get('actors') or [] if a.get('name')])
    return found or (_stated_holder(state, item) if field == 'position' and stated_in_hand(item) else None)


def worn_by(state: dict, prop: str) -> str | None:
    """The actor who carries this prop on the body (a pocket, pouch, vest, belt, holster), not in a hand."""
    item = next((p for p in state.get('props') or [] if p.get('name') == prop), None)
    text = str((item or {}).get('position') or '')
    return holder if not stated_in_hand(item) and (holder := prop_holder(state, prop)) and BODY_WORN.search(text) and not re.search(
        r"\b(?:hands?|fists?|grip|fingers|palms?)\b", text, re.I) else None


def _device_words(text: str) -> set[str]:
    return {w.lower() for w in SCREEN_DEVICE.findall(text)}


def holder_of(state: dict, device: str, names) -> str | None:
    """Who among `names` holds a prop the text names, or one sharing its device word ('Phone' for "her phone")."""
    text, words = device.lower(), _device_words(device)
    return next((holder for prop in state.get('props') or [] if (name := (prop.get('name') or '').lower())
                 and (re.search(rf'\b{re.escape(name)}\b', text) or words & _device_words(name))
                 and (holder := prop_holder(state, prop['name'])) in names), None)


def screen_viewer(state: dict, device: str, names) -> str | None:
    """Who among `names` reads the device: its holder, else whom its prop stands in front of ('on [tutor-desk] in
    front of Philosophy-Tutor': Learning S1P3, Martin's gaze across the room named the terminal too), else whoever's
    gaze names it."""
    text, words = device.lower(), _device_words(device)
    item = next((p for p in state.get('props') or [] if p.get('name') and p['name'].lower() in text), None)
    owner = next(iter(persons_named(str((item or {}).get('position') or ''), names)), None)
    return holder_of(state, device, names) or owner or next(
        (a['name'] for a in state.get('actors') or [] if a.get('name') in names
         and (gaze := (a.get('gaze_target') or '').lower()) and (text in gaze or words & _device_words(gaze))), None)
