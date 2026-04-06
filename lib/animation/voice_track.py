"""VOICE_TRACK=1: a clip shot to recorded speech. The panel's recorded lines become one track the video model plays as it
is and moves the lips to (`capabilities.plays_track`), so a voice is the same in every clip. The voiceover is not in it:
it is laid over the film. `voice-lines` records the lines."""
import math
import re
from pathlib import Path
from typing import Callable

from pydub import AudioSegment
from pydub.silence import detect_leading_silence

from lib.animation.voices import heard_lines
from lib.core.prompts import LINE_PAUSE
from lib.core.utils import line_times

VOICE_TRACK_ENV = 'VOICE_TRACK'
LINES_DIR = Path('voiceover/lines')  # SS_PPP_N.mp3 (or .wav), N the line's place among the panel's spoken ones
TRACKS_DIR = Path('voiceover/tracks')
EDGE = 0.3  # s of silence a track opens and ends with at least
_SUFFIXES = ('.mp3', '.wav')
_QUIET_DB = 40  # below its peak a recording's edge is silence


def line_id(scene_id: int, panel_index: int, n: int | str) -> str:
    return f'{scene_id:02d}_{panel_index:03d}_{n}'


class TrackError(RuntimeError):
    """The panel's track cannot be made: a line is not recorded, or the speech is longer than the clip can be."""


def recording(lines_dir: Path, stem: str) -> Path | None:
    """The recorded line `01_002_3`, its speaker's letters allowed after the number ('01_002_3G.mp3'); one put there by
    hand comes before the plain .mp3 `voice-lines` writes."""
    return next((f for f in sorted(lines_dir.glob(f'{stem}*'), key=lambda f: (f.name == f'{stem}.mp3', f))
                 if f.suffix in _SUFFIXES and re.fullmatch(rf'{stem}[^\W\d_]*', f.stem)), None)


def _trimmed(speech: AudioSegment) -> AudioSegment:
    """The recording without the silence at its edges."""
    quiet = lambda s: detect_leading_silence(s, silence_threshold=speech.max_dBFS - _QUIET_DB)
    return speech[quiet(speech):len(speech) - quiet(speech.reverse())]


def voiced_to_track(panel: dict, scene_id: int, root: Path, fit: Callable[[int], int], default_seconds: int,
                    character_info: dict | None = None) -> tuple[dict, Path | None]:
    """(the panel of a clip shot to its recorded lines, their track; None for a panel nobody speaks in).

    The clip is as long as planned, longer when the speech needs it; `fit` is what the model makes of a length.
    `track_windows` [(start, end, speaker, words, lips seen)] tell the prompt who speaks when."""
    lines, pid = heard_lines(panel, character_info), int(panel['panel_index'])
    panel = {**panel, 'voiceover': ''}
    if not lines:
        return panel, None
    stems = [line_id(scene_id, pid, n) for n in range(1, len(lines) + 1)]
    found = [recording(root / LINES_DIR, stem) for stem in stems]
    if missing := [f'{stem}: {who}: “{text}”' for stem, file, (who, text, _) in zip(stems, found, lines) if file is None]:
        raise TrackError(f'not recorded in {root / LINES_DIR}:\n      ' + '\n      '.join(missing))

    speech = [_trimmed(AudioSegment.from_file(f)) for f in found]
    need = sum(s.duration_seconds for s in speech) + LINE_PAUSE * (len(speech) - 1) + 2 * EDGE
    asked = max(int(panel.get('duration') or default_seconds), math.ceil(need))
    if (seconds := fit(asked)) < need:
        raise TrackError(f'its lines take {need:.1f} s, the longest clip of this model is {seconds} s: split the panel')
    times = line_times([s.duration_seconds for s in speech], seconds, LINE_PAUSE)
    track = AudioSegment.silent(seconds * 1000, frame_rate=44100)
    for s, (start, _) in zip(speech, times):
        track = track.overlay(s, position=int(start * 1000))
    out = root / TRACKS_DIR / f'clip_{scene_id:02d}_{pid:03d}.mp3'
    out.parent.mkdir(parents=True, exist_ok=True)
    track.export(out, format='mp3', bitrate='192k')
    return {**panel, 'duration': asked, 'track_windows': [(*at, *line) for at, line in zip(times, lines)]}, out
