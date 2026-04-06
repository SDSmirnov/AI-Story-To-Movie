"""Recording the film's lines. A paid take lies in `voiceover/takes/` under the hash of what was asked (model, voice, tone,
text), so nothing is paid for twice; `voiceover/lines/` holds its copy under the line's place in the film. A recording put
there by hand is left alone."""
import hashlib
import json
import re
import shutil
from difflib import SequenceMatcher
from pathlib import Path
from typing import Callable, Iterable

from lib.animation.voice_track import LINES_DIR, recording
from lib.audio.voice_markup import words
from lib.core.utils import atomic_write
from lib.llm.base import BaseLLM

TAKES_DIR = Path('voiceover/takes')
TRIES = 3
ALIKE = 0.6  # letters in common: a name the recogniser spells its own way, not another word
_LINE_FILE = re.compile(r'\d{2}_\d{3}_(?:\d+|vo)')


def take_key(model: str, voice: str, tone: str, text: str) -> str:
    return hashlib.sha256('\n'.join((model, voice, tone, text)).encode()).hexdigest()[:24]


def misread(text: str, heard: str) -> tuple[bool, str]:
    """(record it again, what differs). A word added, dropped or replaced by another is a bad take: eleven-v4 says a short
    line twice. One the recogniser spells its own way, or as a number, is only told."""
    want, got = words(text), words(heard)
    if ''.join(want) == ''.join(got):
        return False, ''
    again = any(op in ('insert', 'delete') or op == 'replace' and not ''.join(got[c:d]).isdigit() and
                SequenceMatcher(None, ''.join(want[a:b]), ''.join(got[c:d]), autojunk=False).ratio() < ALIKE
                for op, a, b, c, d in SequenceMatcher(None, want, got, autojunk=False).get_opcodes())
    return again, f'heard “{heard.strip()}”'


class Takes:
    def __init__(self, root: Path):
        self.dir, self.lines = root / TAKES_DIR, root / LINES_DIR

    def file(self, key: str) -> Path:
        return self.dir / f'{key}.mp3'

    def doubt(self, key: str) -> str:
        """What the word check said of the take, '' for a clean one."""
        note = self.dir / f'{key}.json'
        return json.loads(note.read_text(encoding='utf-8'))['doubt'] if note.exists() else ''

    def _ours(self) -> set[str]:
        return {_digest(f) for f in self.dir.rglob('*.mp3')}

    def by_hand(self, ids: Iterable[str]) -> set[str]:
        """The lines whose recording in lines/ is no take of ours."""
        ours = self._ours()
        return {i for i in ids if (f := recording(self.lines, i)) and _digest(f) not in ours}

    def record(self, llm: BaseLLM, key: str, text: str, voice: str, tone: str, hear: Callable[[Path], str]) -> bool:
        """One take with the right words, out of TRIES; else the one nearest to them, its doubt noted. False: none came."""
        self.dir.mkdir(parents=True, exist_ok=True)
        tries = []
        for n in range(TRIES):
            part = self.dir / f'{key}.try{n}.part.mp3'
            if not llm.make_speech(text, voice, part, tone=tone):
                break
            heard = hear(part)
            again, told = misread(text, heard)
            tries.append((SequenceMatcher(None, words(text), words(heard), autojunk=False).ratio() - again, part, told))
            if not again:
                break
        if not tries:
            return False
        _, best, told = max(tries, key=lambda t: t[0])
        if self.file(key).exists():  # recorded anew: the old one was paid for too
            old = self.dir / 'old'
            old.mkdir(exist_ok=True)
            self.file(key).replace(old / f'{key}.{len(list(old.glob(f"{key}.*")))}.mp3')
        best.replace(self.file(key))
        atomic_write(self.dir / f'{key}.json', json.dumps({'text': text, 'voice': voice, 'tone': tone, 'doubt': told},
                                                          ensure_ascii=False))
        for _, part, _ in tries:
            part.unlink(missing_ok=True)
        return True

    def lay_out(self, keys: dict[str, str], ids: set[str]) -> None:
        """lines/ as the screenplay now stands: each line's take ({id: key}) under its place, and no copy of ours at a
        place the film (`ids`) no longer has."""
        self.lines.mkdir(parents=True, exist_ok=True)
        ours = self._ours()
        for f in self.lines.glob('*.mp3'):
            if f.stem not in ids and _LINE_FILE.fullmatch(f.stem) and _digest(f) in ours:
                f.unlink()
        for i, key in keys.items():
            if self.file(key).exists():
                shutil.copyfile(self.file(key), self.lines / f'{i}.mp3')


def _digest(file: Path) -> str:
    return hashlib.sha256(file.read_bytes()).hexdigest()
