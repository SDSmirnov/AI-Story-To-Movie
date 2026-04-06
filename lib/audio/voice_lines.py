"""The film's spoken lines and who voices them: what `voice-lines` records and VOICE_TRACK=1 shoots to.

`voiceover/list.json` names a voice per speaker, `voiceover/lines.json` holds every line with its tone and stress marks.
Both are the user's to edit; a changed screenplay keeps the edits of every line it still has."""
import json
import re
from pathlib import Path
from typing import NamedTuple

from lib.animation.voice_track import line_id
from lib.animation.voices import SAME_SPEAKER, heard_lines, unquoted
from lib.core.utils import atomic_write, delivery
from lib.studio.screenwriter.cast import person

VOICES_FILE = Path('voiceover/list.json')
LINES_FILE = Path('voiceover/lines.json')
NARRATOR = 'Narrator'
VOICEOVER = 'vo'  # the panel's voiceover stands apart from its numbered lines: 02_003_vo.mp3
SPEECH_MODEL = 'elevenlabs/eleven-v4'
_NARRATOR_NAMES = {'narrator', 'рассказчик'}
ACUTE = '\u0301'
WORD = re.compile(rf'[\w{ACUTE}]+')


class Voices(NamedTuple):
    model: str
    by_speaker: dict[str, str]  # a base ref's name, NARRATOR, or the label of someone with no card
    stress: dict[str, str]  # a word as written → the same word with its stress mark


def speaker_name(name: str, refs: dict) -> str:
    """Who `name` is: a base ref, NARRATOR, else the name as it stands."""
    return NARRATOR if name.strip().lower() in _NARRATOR_NAMES | {''} else person(name, refs) or name.strip()


def script_lines(scenes: list[dict], refs: dict) -> list[dict]:
    """Every line with words, in film order: {id, speaker, source}. A voiceover is the narrator's, or the thought of the
    person `voiceover_settings` names."""
    out = []
    for scene in scenes:
        for panel in scene.get('panels') or []:
            at, who = (int(scene['scene_id']), int(panel['panel_index'])), NARRATOR
            for n, (name, text, _) in enumerate(heard_lines(panel, refs), 1):
                who = who if name == SAME_SPEAKER else name
                out.append({'id': line_id(*at, n), 'speaker': who, 'source': text})
            if text := unquoted(delivery(panel.get('voiceover') or '')[0]):
                actor = (panel.get('voiceover_settings') or {}).get('actor') or ''
                out.append({'id': line_id(*at, VOICEOVER), 'speaker': person(actor, refs) or NARRATOR, 'source': text})
    return out


def with_edits(fresh: list[dict], kept: list[dict]) -> list[dict]:
    """The screenplay's lines with the tone and text their like had in lines.json: the same words of the same speaker,
    first in the same panel, then wherever they moved."""
    pool, out = list(kept), {}
    for same_panel in (True, False):
        for line in fresh:
            if line['id'] in out:
                continue
            hit = next((k for k in pool if (k.get('speaker'), k.get('source')) == (line['speaker'], line['source'])
                        and (not same_panel or k.get('id', '')[:6] == line['id'][:6])), None)
            if hit:
                pool.remove(hit)
                out[line['id']] = hit
    return [{**line, **{k: out.get(line['id'], {}).get(k, '') for k in ('tone', 'text')}} for line in fresh]


def load_lines(path: Path) -> list[dict]:
    return json.loads(path.read_text(encoding='utf-8'))['lines'] if path.exists() else []


def save_lines(path: Path, lines: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(path, json.dumps({'lines': lines}, ensure_ascii=False, indent=2))


def load_voices(path: Path, refs: dict) -> Voices:
    """list.json: {"model", "voices": {"Геракл": {"voice": "bill"}}, "stress": {"бешеный": "бе́шеный"}}."""
    data = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
    named = {speaker_name(who, refs): v.get('voice') if isinstance(v, dict) else v for who, v in (data.get('voices') or {}).items()}
    return Voices(data.get('model') or SPEECH_MODEL, {who: v for who, v in named.items() if v},
                  {bare(word): marked for word, marked in (data.get('stress') or {}).items()})


def voices_template(path: Path, lines: list[dict]) -> None:
    """A list.json with every speaker of the film and no voice yet."""
    path.parent.mkdir(parents=True, exist_ok=True)
    speakers = dict.fromkeys(line['speaker'] for line in lines)
    atomic_write(path, json.dumps({'model': SPEECH_MODEL, 'voices': {who: {'voice': ''} for who in speakers}, 'stress': {}},
                                  ensure_ascii=False, indent=2))


def bare(word: str) -> str:
    return word.replace(ACUTE, '').lower()


def spoken_text(line: dict, stress: dict[str, str]) -> str:
    """What the voice is given: the marked text, list.json's `stress` over it."""
    def marked(m: re.Match) -> str:
        word = stress.get(bare(m[0]), m[0])
        return word[:1].upper() + word[1:] if m[0][:1].isupper() else word
    return WORD.sub(marked, line.get('text') or line['source'])
