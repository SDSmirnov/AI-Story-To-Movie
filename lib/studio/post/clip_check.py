"""What a finished clip says against what its panel should: lines unheard, words nobody wrote, and frames of the moments
when one person speaks and another is on screen, for a person to see whose lips move. No model judges them."""
import json
import logging
import os
import re
import subprocess
from difflib import SequenceMatcher
from pathlib import Path
from typing import Callable, NamedTuple

from PIL import Image

from lib.animation.base import clip_path_for_panel
from lib.animation.voices import _label, spoken_lines
from lib.audio.whisper import load_whisper
from lib.core.project import Project
from lib.core.utils import LIPS_HIDDEN
from lib.studio.artist.sheets import compose

logger = logging.getLogger(__name__)

HEARD = 0.5  # of a line's words: the recogniser mishears names and stage Russian
STRAY = 3  # words in a row that no line has
_STEM = 4  # letters: the recogniser changes endings («чем богатой, тем и радой»)
_FRAMES = 3  # per line on the sheet
_WORD = re.compile(r'\w+')


class Line(NamedTuple):
    speaker: str
    text: str
    start: float | None = None  # None: not heard
    end: float | None = None


def _words(text: str) -> list[str]:
    return [w.replace('ё', 'е')[:_STEM] for w in _WORD.findall(text.lower())]


def match_lines(lines: list[tuple[str, str]], heard: list[dict]) -> tuple[list[Line], list[str]]:
    """The lines with the seconds they are heard at, and the runs of words no line has; heard: [{word, start, end}]."""
    want = [_words(text) for _, text in lines]
    got = [(w, h) for h in heard for w in _words(h['word'])]
    at, used = [[] for _ in lines], set()

    def take(which: list[int]) -> None:
        """The words of these lines, in order, among those heard and not taken; too few of a line's leave it unheard."""
        words, free = [(w, i) for i in which for w in want[i]], [k for k in range(len(got)) if k not in used]
        for a, b, size in SequenceMatcher(None, [w for w, _ in words], [got[k][0] for k in free], autojunk=False).get_matching_blocks():
            for n in range(size):
                at[words[a + n][1]].append(free[b + n])
        for i in which:
            at[i] = at[i] if at[i] and len(at[i]) >= HEARD * len(want[i]) else []
            used.update(at[i])

    take(list(range(len(lines))))
    for i in range(len(lines)):  # one said out of its turn
        if not at[i]:
            take([i])
    out = [Line(speaker, text, *((got[k[0]][1]['start'], got[k[-1]][1]['end']) if k else ()))
           for (speaker, text), k in zip(lines, at)]
    inside = {k for k, (_, h) in enumerate(got) if any(x.start is not None and x.start <= h['start'] < x.end for x in out)}
    strays, run = [], []
    for k in range(len(got) + 1):
        if k < len(got) and k not in used | inside:
            run.append(got[k][1]['word'].strip())
        else:
            strays += [' '.join(run)] if len(run) >= STRAY else []
            run = []
    return out, strays


def silent_faces(panel: dict, speaker: str | None) -> list[str]:
    """Who is in frame with a face to see while `speaker` is heard, and must keep their lips closed."""
    return [a['name'] for a in (panel.get('state') or {}).get('actors') or []
            if a.get('in_frame') and a.get('name') and a['name'] != speaker and a.get('lips') not in LIPS_HIDDEN]


def _frame(clip: Path, second: float, out: Path) -> Path:
    subprocess.run(['ffmpeg', '-y', '-v', 'error', '-ss', f'{second:.2f}', '-i', str(clip), '-frames:v', '1', str(out)],
                   check=True, capture_output=True)
    return out


def check_scene(project: Project, scene: dict, transcribe: Callable[[Path, Path], list[dict]]) -> dict:
    """{'findings': [str], 'sheet': Path | None} of a scene's clips; transcribe(clip, cache) → its words with seconds."""
    sid, work = scene['scene_id'], project.output_dir / 'clips' / 'check'
    findings, cells = [], []
    for panel in scene.get('panels', []):
        pid = panel['panel_index']
        clip = clip_path_for_panel(Path(f'{sid:03d}_{pid:02d}_static.png'), project.output_dir / 'clips')
        if not clip.exists():
            continue
        work.mkdir(parents=True, exist_ok=True)
        spoken = spoken_lines(panel, project.character_info)
        lines, strays = match_lines([(head, text) for head, text, _ in spoken], transcribe(clip, work / f'{clip.stem}.json'))
        findings += [f"S{sid}P{pid} not heard: {x.speaker or 'narrator'}: “{x.text}”" for x in lines if x.start is None]
        findings += [f'S{sid}P{pid} heard, in no line: “{words}”' for words in strays]
        for k, (line, (_, _, ref)) in enumerate(zip(lines, spoken)):
            if line.start is None or not (quiet := silent_faces(panel, ref)):
                continue
            for n in range(_FRAMES):
                at = line.start + (line.end - line.start) * (n + 0.5) / _FRAMES
                cells.append((_frame(clip, at, work / f'{clip.stem}_{k}_{n}.png'),
                              f"P{pid} {at:.1f}s {ref or _label(line.speaker) or 'narrator'} speaks; closed lips: {', '.join(quiet)}"))
    sheet = None
    if cells:
        sheet = work / f'scene_{sid:03d}_lips.png'
        compose([cells], [_ratio(cells[0][0])], cols=_FRAMES, row_h=360).save(sheet)
    return {'findings': findings, 'sheet': sheet}


def _ratio(image: Path) -> float:
    with Image.open(image) as img:
        return img.width / img.height


def whisper_words(language: str | None = None) -> Callable[[Path, Path], list[dict]]:
    """A transcriber on one loaded model, each clip's words cached beside its frames until the clip or the model changes."""
    model = None

    def transcribe(clip: Path, cache: Path) -> list[dict]:
        nonlocal model
        stamp = [clip.stat().st_mtime_ns, clip.stat().st_size, language, os.getenv('AI_WHISPER_MODEL')]
        if cache.exists() and (kept := json.loads(cache.read_text(encoding='utf-8'))).get('of') == stamp:
            return kept['words']
        model = model or load_whisper()
        segments, _ = model.transcribe(str(clip), language=language, word_timestamps=True, vad_filter=True)
        words = [{'word': w.word, 'start': w.start, 'end': w.end} for s in segments for w in s.words or []]
        cache.write_text(json.dumps({'of': stamp, 'words': words}, ensure_ascii=False, indent=2), encoding='utf-8')
        return words
    return transcribe
