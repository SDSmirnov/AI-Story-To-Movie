"""Audio commands: tts, voice-lines, dub, voiceover, duck, dynamic-subtitles."""
import json
import logging
import re
import shlex
import stat
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from lib.audio.dubbing import run_dubbing
from lib.audio.ducking import run_ducking
from lib.audio.dynamic_subtitles import run_transcribe_srt, run_dynamic_subtitles
from lib.audio.tts import generate_sfx, generate_speech, parse_speech_input
from lib.audio.voice_lines import (LINES_FILE, VOICES_FILE, load_lines, load_voices, save_lines, script_lines, spoken_text,
                                   voices_template, with_edits)
from lib.audio.voice_markup import is_russian, issue, mark_up
from lib.audio.voice_takes import Takes, take_key
from lib.audio.whisper import load_whisper
from lib.commands.common import _make_llm, load_named_refs
from lib.core.project import Project
from lib.core.utils import delivery
from lib.llm.openrouter import OpenRouterLLM
from lib.studio.refs.ref_store import load_character_refs
from lib.studio.screenwriter.cast import person

logger = logging.getLogger(__name__)


def cmd_tts(args):
    output = Path(args.output)
    if args.tts_command == "speech":
        voice, tone, text = parse_speech_input(args.text)
        logger.info(f"Generating speech: [{voice}] [{tone}] {text[:60]}...")
        project = Project()
        llm = _make_llm(args.llm, project)
        ok = generate_speech(text, voice, tone, output, llm=llm)
    else:  # sfx
        logger.info(f"Generating SFX: {args.prompt} ({args.duration}s)...")
        ok = generate_sfx(args.prompt, args.duration, output)

    if ok:
        logger.info(f"✅ Saved: {output}")
    else:
        logger.error("❌ Audio generation failed")
        sys.exit(1)


def cmd_dub(args):
    run_dubbing(
        video_path=args.video,
        output_path=args.output,
        context_path=args.context or "",
        plan_cache=args.plan_cache,
        transcription_cache=args.transcription_cache,
        llm=_make_llm(args.llm, Project()),
    )
    logger.info(f"\n✅ Dubbing done: {args.output}")


def cmd_voiceover(args):
    project = Project()
    meta_path = project.output_dir / "animation_metadata.json"
    if not meta_path.exists():
        logger.error("❌ animation_metadata.json not found. Run 'screenplay' first.")
        sys.exit(1)

    metadata = json.loads(meta_path.read_text(encoding='utf-8'))
    out_dir = args.out_dir
    load_character_refs(project)
    refs = project.character_info

    lines = [
        "#!/usr/bin/env bash",
        "set -euo pipefail",
        f"mkdir -p {shlex.quote(out_dir)}",
        "",
    ]
    count = 0

    for scene in metadata.get('scenes', []):
        scene_id = scene['scene_id']
        for panel in scene.get('panels', []):
            panel_idx = panel.get('panel_index', 0)
            vo_text = (panel.get('voiceover') or '').strip()
            if not delivery(vo_text)[0]:  # none, or only a sound ('Ха-ха!'): tts would fail and stop the script
                continue

            vs = panel.get('voiceover_settings') or {}
            gender = vs.get('gender', 'male').lower().strip()
            voice = ((refs.get(person(vs.get('actor') or '', refs)) or {}).get('voice') or '').replace(']', '')
            tone = ', '.join(filter(None, [(vs.get('tone') or '').strip(), voice.strip()])) or 'neutral'
            # Build the prefixed string that parse_speech_input expects:
            # "<voice_key> [tone <descriptors>]: <text>"
            tts_input = f"{gender} [tone {tone}]: {vo_text}"

            slug = re.sub(r'\W+', '-', vo_text, flags=re.IGNORECASE | re.UNICODE).strip('-').lower()
            slug = slug[:40] or "vo"

            out_file = f"{out_dir}/scene_{scene_id:03d}_{panel_idx:02d}_{slug}.wav"
            lines.append(
                f"python cli.py --llm \"${{LLM:-openrouter}}\" tts speech {shlex.quote(tts_input)} {shlex.quote(out_file)}"
            )
            count += 1

    lines.append("")
    script_path = Path(args.output)
    script_path.write_text("\n".join(lines), encoding='utf-8')
    script_path.chmod(script_path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    logger.info(f"✅ {script_path} written: {count} voiceover(s)")


VOICE_JOBS = 4  # lines recorded at once


def _hearing(language: str | None):
    """file → the words heard in it; one model, one file at a time."""
    model, lock = load_whisper('small'), threading.Lock()

    def hear(file: Path) -> str:
        with lock:
            return ' '.join(s.text for s in model.transcribe(str(file), language=language)[0])
    return hear


def cmd_voice_lines(args):
    project = Project()
    root, meta_path = project.output_dir, project.output_dir / 'animation_metadata.json'
    if not meta_path.exists():
        logger.error("❌ animation_metadata.json not found. Run 'screenplay' first.")
        sys.exit(1)
    load_named_refs(project)
    scenes = json.loads(meta_path.read_text(encoding='utf-8')).get('scenes', [])
    lines = with_edits(script_lines(scenes, project.character_info), load_lines(root / LINES_FILE))
    chosen = [line for line in lines if args.scene in ('all', str(int(line['id'][:2])))
              and args.panel in ('all', str(int(line['id'][3:6])))]
    voices_path = Path(args.voices) if args.voices else root / VOICES_FILE
    if not voices_path.exists():
        voices_template(voices_path, lines)
        logger.info(f'📝 {voices_path} written: give every speaker a voice in it')
    voices, takes = load_voices(voices_path, project.character_info), Takes(root)
    by_hand = takes.by_hand(line['id'] for line in chosen)
    ours = [line for line in chosen if line['id'] not in by_hand]
    keys = lambda: {line['id']: take_key(voices.model, voices.by_speaker.get(line['speaker'], ''), line['tone'],
                                         spoken_text(line, voices.stress)) for line in lines}
    mute = sorted({line['speaker'] for line in ours} - set(voices.by_speaker))

    if args.dry_run:
        known, to_pay = keys(), 0
        for line in chosen:
            done = line['id'] in by_hand or takes.file(known[line['id']]).exists()
            to_pay += 0 if done and not (args.force and line in ours) else len(line['source'])
            state = 'by hand' if line['id'] in by_hand else 'recorded' if done else 'to record' if line['text'] else 'to mark up and record'
            logger.info(f"{line['id']}  {line['speaker']} ({voices.by_speaker.get(line['speaker'], 'NO VOICE')})  [{line['tone']}]  "
                        f"{spoken_text(line, voices.stress)}  – {state}")
        logger.info(f'\n{len(chosen)} line(s), about {to_pay} characters to record with {voices.model}; nothing was sent'
                    + (f"\n⚠️  No voice in {voices_path}: {', '.join(mute)}" if mute else ''))
        return
    if mute:
        logger.error(f"❌ No voice in {voices_path}: {', '.join(mute)}. Nothing was sent")
        sys.exit(1)
    if not project.openrouter_api_key:
        logger.error('❌ OPENROUTER_API_KEY not set')
        sys.exit(1)

    if any(not line['text'] for line in ours):
        llm = _make_llm(args.llm, project)
        for scene in scenes:
            if own := [line for line in ours if int(line['id'][:2]) == int(scene['scene_id'])]:
                mark_up(llm, scene, own)
                save_lines(root / LINES_FILE, lines)  # scene by scene: a later failure keeps what was paid for
    save_lines(root / LINES_FILE, lines)

    known = keys()
    wanted = {known[line['id']]: line for line in ours if args.force or not takes.file(known[line['id']]).exists()}
    lost = set()  # takes: one may serve several lines with the same words
    if wanted:
        hear = _hearing('ru' if is_russian(' '.join(line['source'] for line in lines)) else None)
        speech = OpenRouterLLM(api_key=project.openrouter_api_key, text_model='', image_model='', tts_model=voices.model)

        def record(key: str, line: dict) -> None:
            if takes.record(speech, key, spoken_text(line, voices.stress), voices.by_speaker[line['speaker']], line['tone'], hear):
                logger.info(f"🎙️  {line['id']} {line['speaker']}: {spoken_text(line, voices.stress)}")
            else:
                lost.add(key)
        with ThreadPoolExecutor(VOICE_JOBS) as pool:
            list(pool.map(record, wanted, wanted.values()))
    takes.lay_out({line['id']: known[line['id']] for line in ours}, {line['id'] for line in lines})

    for line in ours:
        told = [issue(line['source'], line['text']), takes.doubt(known[line['id']])]
        if told := '; '.join(filter(None, told)):
            logger.warning(f"👂 {line['id']} {line['speaker']}: “{spoken_text(line, voices.stress)}”: {told}")
    if by_hand:
        logger.info(f"✋ Recorded by hand, left as they are: {', '.join(sorted(by_hand))}")
    lost = sorted(line['id'] for line in ours if known[line['id']] in lost)
    logger.info(f'\n✅ {len(chosen) - len(lost)} of {len(chosen)} line(s) in {takes.lines}/. Listen to them: code cannot tell a wrong '
                f'stress. To change one, edit {root / LINES_FILE} and run again')
    if lost:
        logger.error(f"❌ Not recorded: {', '.join(lost)}")
        sys.exit(2)


def cmd_srt(args):
    run_transcribe_srt(
        video_path=args.video,
        output_path=args.output,
        transcription_cache=args.transcription_cache,
        language=args.language,
    )
    logger.info(f"\n✅ SRT saved: {args.output}")


def cmd_dynamic_subtitles(args):
    run_dynamic_subtitles(
        video_path=args.input,
        srt_path=args.srt,
        output_path=args.output,
        whisper_cache=args.whisper_cache,
        ass_output=args.ass_output,
        word_srt_output=args.word_srt_output,
        use_whisper=not args.no_whisper,
        whisper_language=args.language,
        font_size=args.font_size,
        margin_v=args.margin_v,
        overlay_only=args.overlay_only,
        overlay_fps=args.overlay_fps,
    )
    logger.info("\n✅ Dynamic subtitles done: %s", args.output)


def cmd_duck(args):
    try:
        run_ducking(
            video_path=args.video,
            dubbed_path=args.dubbed,
            output_path=args.output,
            duck_db=args.duck_db,
            threshold_db=args.threshold,
            min_silence_ms=args.min_silence,
            fade_ms=args.fade,
            padding_ms=args.padding,
            do_normalize=args.normalize,
            metadata_path=args.metadata,
            cut_dir=args.cut_dir,
            clips_dir=args.clips_dir,
            silence=args.silence_windows,
        )
    except RuntimeError as e:
        logger.error(f"❌ {e}")
        sys.exit(1)
    logger.info(f"\n✅ Ducking done: {args.output}")


def register(sub):
    p = sub.add_parser('tts', help='Generate speech (Gemini TTS) or SFX (ElevenLabs)')
    p.set_defaults(func=cmd_tts)
    tts_sub = p.add_subparsers(dest='tts_command', required=True)
    sp = tts_sub.add_parser('speech', help='Generate speech from text')
    sp.add_argument('text', help='Text with optional voice/tone: "Female [tone sad]: Hello"')
    sp.add_argument('output', help='Output audio file (wav/mp3)')
    sp = tts_sub.add_parser('sfx', help='Generate sound effect')
    sp.add_argument('prompt', help='Sound description')
    sp.add_argument('duration', type=float, help='Duration in seconds')
    sp.add_argument('output', help='Output audio file (mp3)')

    p = sub.add_parser('dub', help='Smart AI dubbing pipeline (Whisper → translation → TTS)')
    p.add_argument('video', help='Input video file (MP4)')
    p.add_argument('output', help='Output dubbed audio (MP3)')
    p.add_argument('context', nargs='?', default='', help='Optional context text file path')
    p.add_argument('--plan-cache', default='dubbing_plan.json', help='Dubbing plan cache file')
    p.add_argument('--transcription-cache', default='transcription_cache.json', help='Whisper cache file')
    p.set_defaults(func=cmd_dub)

    p = sub.add_parser('voice-lines', help="Record every line of the screenplay, the narrator's too, for VOICE_TRACK=1")
    p.add_argument('scene', nargs='?', default='all', help='Scene number or "all"')
    p.add_argument('panel', nargs='?', default='all', help='Panel number or "all"')
    p.add_argument('--voices', default='', help='Who has which voice (default: cinematic_render/voiceover/list.json)')
    p.add_argument('--dry-run', action='store_true', help='Show the lines, voices and characters to pay for; send nothing')
    p.add_argument('--force', action='store_true', help='Record again lines that are recorded; the old takes stay in takes/old/')
    p.set_defaults(func=cmd_voice_lines)

    p = sub.add_parser('voiceover', help='Generate voiceover.sh script from animation_metadata.json')
    p.add_argument('--out-dir', default='cinematic_render/voiceover',
                   help='Output directory for generated .wav files (default: cinematic_render/voiceover)')
    p.add_argument('--output', default='voiceover.sh',
                   help='Path for the generated shell script (default: voiceover.sh)')
    p.set_defaults(func=cmd_voiceover)

    p = sub.add_parser('srt', help='Transcribe video/audio with Whisper → SRT file for manual editing')
    p.add_argument('video', help='Input video (MP4) or audio file (WAV/MP3)')
    p.add_argument('output', help='Output SRT file')
    p.add_argument('--transcription-cache', default='transcription_cache.json',
                   help='Whisper transcription cache file')
    p.add_argument('--language', default=None,
                   help='Audio language for Whisper, e.g. "en", "ru" (auto-detect if omitted)')
    p.set_defaults(func=cmd_srt)

    p = sub.add_parser('dynamic-subtitles', help='Burn karaoke-style dynamic subtitles onto video')
    p.add_argument('input', help='Input video (MP4)')
    p.add_argument('output', help='Output video with subtitle overlay (MP4)')
    p.add_argument('--srt', required=True, help='Input SRT subtitle file (phrase-level)')
    p.add_argument('--no-whisper', action='store_true',
                   help='Skip Whisper alignment, use even word split')
    p.add_argument('--language', default=None,
                   help='Audio language for Whisper, e.g. "en", "ru" (auto-detect if omitted)')
    p.add_argument('--font-size', type=int, default=68, help='Subtitle font size (default: 68)')
    p.add_argument('--margin-v', type=int, default=340,
                   help='Vertical margin from bottom in pixels (default: 340 ≈ 82%% from top, above YouTube Shorts UI)')
    p.add_argument('--whisper-cache', default='dynamic_subtitles_words.json',
                   help='Whisper word timestamps cache file')
    p.add_argument('--ass-output', default=None, help='Save generated ASS file to this path')
    p.add_argument('--word-srt-output', default=None,
                   help='Save word-level SRT to this path')
    p.add_argument('--overlay-only', action='store_true',
                   help='Output transparent overlay instead of burning onto source video. '
                        'Use .mov (ProRes 4444) or .webm (VP9) as output extension.')
    p.add_argument('--overlay-fps', type=int, default=30,
                   help='FPS for transparent overlay video (default: 30)')
    p.set_defaults(func=cmd_dynamic_subtitles)

    p = sub.add_parser('duck', help='Auto-duck original audio during dubbed speech')
    p.add_argument('video', help='Input MP4 with original audio')
    p.add_argument('dubbed', help='Dubbed audio MP3')
    p.add_argument('output', help='Output MP3 with ducking applied')
    p.add_argument('--duck-db', type=float, default=-15, help='Volume reduction in dB (default: -15)')
    p.add_argument('--threshold', type=float, default=-40, help='Speech detection threshold dB (default: -40)')
    p.add_argument('--min-silence', type=int, default=300, help='Min silence gap ms (default: 300)')
    p.add_argument('--fade', type=int, default=50, help='Fade length ms (default: 50)')
    p.add_argument('--padding', type=int, default=100, help='Padding around speech ms (default: 100)')
    p.add_argument('--normalize', action='store_true', help='Normalize output volume')
    p.add_argument('--metadata', default='cinematic_render/animation_metadata.json',
                   help='Panels whose sound_design asks for silence mute the audio over their window')
    p.add_argument('--cut-dir', default='cinematic_render/cut', help='Autocut clips: the timeline (first choice)')
    p.add_argument('--clips-dir', default='cinematic_render/clips', help='Raw clips: the timeline without a cut')
    p.add_argument('--no-silence-windows', dest='silence_windows', action='store_false',
                   help='Duck under speech only; ignore sound_design silence')
    p.set_defaults(func=cmd_duck)
