"""Tone and stress marks of the film's lines: a text model writes them, code checks that no word changed."""
import logging
import re

from lib.audio.voice_lines import ACUTE, WORD, bare
from lib.core.schemas import VOICE_MARKUP_SCHEMA
from lib.llm.base import BaseLLM

logger = logging.getLogger(__name__)

ATTEMPTS = 3
TONE_WORDS = 6
_UNSTRESSED = {'из-за', 'из-под'}
_BARE_YO = re.compile(r'(?<!\bне )\b(?:во?|на|об?|обо|при) (?:чем|нем|всем|моем|твоем|своем)\b', re.I)  # «в чём», but «не́ о чем»
_VOWEL = re.compile(r'[аеёиоуыэюя]', re.I)
_STRESS = (f"- `text`: the line word for word, with a stress mark (U+0301, as in «бе{ACUTE}шеный») right after the stressed vowel of "
           "every word of two or more syllables, and «ё», with no mark on it, written wherever it is said, in one-syllable words "
           "too («всё», «в чём», «нёс»). Stress each word as its meaning in "
           f"this line asks («за{ACUTE}мок» or «замо{ACUTE}к»).")
_PLAIN = "- `text`: the line word for word."


def is_russian(text: str) -> bool:
    return bool(re.search(r'[а-яё]', text, re.I)) and not re.search(r'[іїєґ]', text, re.I)


def words(text: str) -> list[str]:
    return [bare(w).replace('ё', 'е') for w in WORD.findall(text)]


def issue(source: str, text: str) -> str:
    """Why `text` cannot stand for `source`: other words, or a word without its one stress; '' when it can."""
    if words(source) != words(text):
        return 'its words differ from the line'
    if not is_russian(source):
        return ''
    if yo := _BARE_YO.search(text.replace(ACUTE, '')):
        return f'«{yo[0]}» is said with «ё»'
    lent = False  # «до́ смерти»: the preposition carries the stress of the word after it
    for compound in re.findall(rf'{WORD.pattern}(?:-{WORD.pattern})*', text):
        for word in compound.split('-'):
            marks = [i for i, c in enumerate(word) if c == ACUTE]
            if len(marks) > 1 or any(not i or not _VOWEL.match(word[i - 1]) for i in marks):
                return f'«{word}»: one mark, right after a vowel'
        if ACUTE in compound and bare(compound) in _UNSTRESSED:
            return f'«{compound}» has no stress of its own'
        stressed, long = ACUTE in compound or 'ё' in compound.lower(), len(_VOWEL.findall(compound)) > 1
        if long and not stressed and not lent and compound.lower() not in _UNSTRESSED:
            return f'«{compound}» has no stress mark'
        lent = stressed and not long
    return ''


def _told(panel: dict) -> str:
    """What the panel says of how its lines sound: the action, the mood, the lines in order, the voiceover's own tone."""
    voiceover = (panel.get('voiceover') or '').strip()
    return '\n'.join(filter(None, [
        f"P{panel['panel_index']}: {(panel.get('motion_intent') or '').strip()} ({panel.get('emotional_beat') or ''})",
        (panel.get('dialogue') or '').strip(),
        voiceover and f"Voiceover ({(panel.get('voiceover_settings') or {}).get('tone') or 'no tone given'}): {voiceover}"]))


def _prompt(scene: dict, lines: list[dict], refused: dict[str, str]) -> str:
    panels = '\n'.join(map(_told, scene.get('panels') or []))
    asked = '\n'.join(f"{line['id']} | {line['speaker']} | {line['source']}"
                      + (f"\n   REJECTED LAST TIME: {why}" if (why := refused.get(line['id'])) else '') for line in lines)
    return (f"You direct the actors who voice a film. Scene: {scene.get('scene_logline') or ''}\n\n{panels}\n\n"
            f"For each line below, `id | speaker | words`, return:\n"
            f"- `tone`: how it is said, two to four words, in the language of the line, as an answer to the line before it; a voiceover keeps the tone given for it.\n"
            f"{_STRESS if is_russian(' '.join(line['source'] for line in lines)) else _PLAIN}\n"
            f"Keep the punctuation. Add, drop or change no word.\n\nLINES:\n{asked}")


def mark_up(llm: BaseLLM, scene: dict, lines: list[dict]) -> None:
    """Fills tone and text of the scene's lines that have no text; one refused ATTEMPTS times stays as the screenplay has it."""
    left, refused = [line for line in lines if not line['text']], {}
    for _ in range(ATTEMPTS):
        if not left:
            break
        reply = {r.get('id'): r for r in (llm.make_json(_prompt(scene, left, refused), VOICE_MARKUP_SCHEMA) or {}).get('lines') or []}
        for line in left:
            got = reply.get(line['id']) or {}
            text = re.sub(f'(?<=ё){ACUTE}', '', (got.get('text') or '').strip(), flags=re.I)
            if why := issue(line['source'], text):
                refused[line['id']] = why
                continue
            line.update(text=text, tone=' '.join(re.sub(r'[\[\]]', '', got.get('tone') or '').split()[:TONE_WORDS]))
        left = [line for line in left if not line['text']]
    for line in left:
        line['text'] = line['source']
