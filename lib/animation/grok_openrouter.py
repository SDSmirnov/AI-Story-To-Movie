"""
GrokOpenRouterAnimator — video generation via OpenRouter (x-ai/grok-imagine-video-1.5).

Alternative to GrokAnimator (lib/animation/grok.py), which talks to xai_sdk directly;
this backend goes through OpenRouterLLM.generate_video() (async submit/poll/download
over OpenRouter's REST API), so it needs only OPENROUTER_API_KEY.

Prompt path (Item 3): shared structured builder; refs come from the Item 2
assembler on this animator's own project context. The old raw-dict prompt
(ANIMATION_PROHIBITIONS / hardcoded genre+lens) is sent only with VIDEO_PROMPT_SIMPLE=1.
"""
import json
import logging
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Optional

from lib.animation.base import BaseAnimator, clip_path_for_panel, keep_take, log_take, qa_failed, save_prompt
from lib.animation.capabilities import MODELS, caps_for, default_video_model, plan_clip
from lib.animation.refs import RefBite, assemble_refs, default_max_refs, _RefCatalog
from lib.animation.prompt_builder import POST_VOICE_ENV, _without_voiceover, build_video_prompt, simple_video_prompt, build_spatial_map
from lib.animation.lean_prompt import LEAN, LEAN_ENV, lean_video_prompt
from lib.animation.public_link import link_name, public_links
from lib.animation.voice_track import VOICE_TRACK_ENV, TrackError, voiced_to_track
from lib.animation.voices import post_voiced, resolve_voice, simple_speech
from lib.llm import manual as manual_llm
from lib.llm.openrouter import OpenRouterLLM, build_video_payload
from lib.core.utils import atomic_write
from lib.studio.continuity.ledger import area_of, panel_place
from lib.studio.refs.ref_errors import RefResolutionError
from lib.studio.refs.variations import location_variation_key

logger = logging.getLogger(__name__)

DEFAULT_DURATION = 6
MASTER_SECONDS = 2
DEFAULT_RESOLUTION = os.getenv('AI_VIDEO_RESOLUTION', '720p')
DEFAULT_ASPECT = os.getenv('AI_VIDEO_ASPECT', '9:16')
BATCH_SIZE = 4  # concurrent OpenRouter video jobs (each submits then polls for minutes)
POLL_INTERVAL = 10
TIMEOUT = 900

# Duration range for the DEFAULT model (model page: 1-15 s). The EFFECTIVE
# cap depends on the transport: reference-to-video is capped at 10 s
# (MEASURED: an 11 s request with input_references returns HTTP 400
# "Duration 11s exceeds the maximum allowed for reference-to-video, which
# is 10s"), while text/image modes run to the full 15 s. We use the refs
# transport, so 10 s is the real ceiling. lib/animation/capabilities.py
# owns these rules.
MIN_DURATION, MAX_DURATION = 1, 15

# last_frame passthrough on OpenRouter is UNVERIFIED (model page lists only
# frame_type "first_frame"). Flip this env to 1 only after the passthrough
# probe confirms it (GROK-VIDEO-PLAN probe 2 / Item 4).
SEND_LAST_FRAME_ENV = 'AI_OPENROUTER_LAST_FRAME'

# 1 = the request the x.ai provider sent before 3cb39d1: the old raw-field prompt
# (prompt_builder.simple_video_prompt) and the first frame only, as image-to-video.
SIMPLE_PROMPT_ENV = 'VIDEO_PROMPT_SIMPLE'


def _raise_failed(failures: list[tuple[str, BaseException]], total: int) -> None:
    if failures:
        names = ", ".join(name for name, _ in failures[:5])
        more = "" if len(failures) <= 5 else f" (+{len(failures) - 5} more)"
        raise RuntimeError(f"{len(failures)}/{total} clip(s) failed: {names}{more}")


def _clamp_duration(d, model: str = None, using_references: bool = True) -> int:
    """Clamp a requested duration to what the model will accept.

    `using_references` defaults to True because our transport is refs-only
    (Item 2), and reference mode has the 10 s cap.
    """
    try:
        d = int(d)
    except (TypeError, ValueError):
        d = DEFAULT_DURATION
    caps = caps_for(model or default_video_model())
    return caps.clamp_seconds(d, using_references)


def _job_file(clip: Path) -> Path:
    """The clip's paid video job, there while it runs (`OpenRouterLLM.generate_video`)."""
    return clip.with_suffix('.job.json')


class GrokOpenRouterAnimator(BaseAnimator):
    """
    Video generation via OpenRouter (x-ai/grok-imagine-video-1.5).

    Single-panel interface via animate(); batch interface via run_all().
    `project` supplies the ref catalog for the Item 2 assembler (character_info
    is loaded by the command layer); `llm` is injectable for tests.
    """

    def __init__(
        self,
        api_key: str,
        model: str = None,
        duration: int = DEFAULT_DURATION,
        resolution: str = DEFAULT_RESOLUTION,
        aspect_ratio: str = None,
        batch_size: int = BATCH_SIZE,
        poll_interval: int = POLL_INTERVAL,
        timeout: int = TIMEOUT,
        project=None,
        llm: OpenRouterLLM = None,
        dry: bool = None,
        prompts: dict = None,
        simple_prompt: bool = None,
    ):
        model = model or default_video_model()
        self.llm = llm if llm is not None else OpenRouterLLM(
            api_key=api_key, text_model="", image_model="", video_model=model)
        self.duration = duration
        self.resolution = resolution or '720p'
        self.aspect_ratio = aspect_ratio or DEFAULT_ASPECT
        # The model id drives the capability envelope (duration cap, whether
        # references are accepted, which resolutions exist).
        self.model = model or default_video_model()
        self.batch_size = batch_size
        self.poll_interval = poll_interval
        self.timeout = timeout
        self.project = project
        # Prompt bundle (style/imagery/setting) for the STYLE PREFIX block.
        self.prompts = prompts or {}
        self._dry = os.getenv('DRY') == '1' if dry is None else dry
        self._simple = os.getenv(SIMPLE_PROMPT_ENV) == '1' if simple_prompt is None else simple_prompt
        self._send_last_frame = os.getenv(SEND_LAST_FRAME_ENV) == '1'
        if self._send_last_frame:
            # Probe 2 (2026-11-10): OpenRouter 400 "the provider integration for
            # model x-ai/grok-imagine-video-1.5 does not support last_frame
            # frame_images". The pin is x.ai-direct only (lib/animation/grok.py).
            logger.warning("    AI_OPENROUTER_LAST_FRAME=1 ignored: the OpenRouter "
                           "integration rejects last_frame (probe 2, 400). Use the "
                           "xai-direct grok.py backend for end-frame pins.")
            self._send_last_frame = False
        self._to_track = os.getenv(VOICE_TRACK_ENV) == '1'
        # Item 8a: per-scene spatial-map cache (computed once per run).
        self._spatial_cache = {}

    # ------------------------------------------------------------------
    # Refs + prompt (Items 2-3)
    # ------------------------------------------------------------------

    def _spatial_map(self, scene: dict, panel: dict | None = None) -> str:
        """Item 8a: per-(scene, place) spatial map, computed once per run."""
        if self.project is None or not scene:
            return ""
        key = (int(scene.get('scene_id', 0)), area_of(panel_place(panel, scene)) if panel else '')
        if key not in self._spatial_cache:
            self._spatial_cache[key] = build_spatial_map(
                scene, _RefCatalog(self.project), panel)
        return self._spatial_cache[key]

    def _prepare(self, scene: dict, panel: dict, panels_dir: Path) -> Optional[dict]:
        """Resolve assets for one panel: refs (assembler), prompt (builder),
        duration clamp, optional end-frame pin. Returns None when the panel
        cannot be rendered (no first frame)."""
        scene_id = int(scene['scene_id'])
        panel_index = int(panel['panel_index'])
        start_path = panels_dir / f"{scene_id:03d}_{panel_index:02d}_static.png"
        if not start_path.exists():
            logger.warning("⚠️  Image not found: %s, skipping", start_path)
            return None
        end_path = panels_dir / f"{scene_id:03d}_{panel_index:02d}_end.png"
        track = None
        if self._to_track:
            fit = lambda seconds: caps_for(self.model).clamp_seconds(seconds, using_references=True)
            panel, track = voiced_to_track(panel, scene_id, self.project.output_dir, fit, self.duration,
                                           getattr(self.project, 'character_info', {}) or {})
        elif os.getenv(POST_VOICE_ENV) == '1':
            wanted = panel.get('duration') or self.duration
            panel = post_voiced(panel, _clamp_duration(wanted, self.model), getattr(self.project, 'character_info', {}) or {})
        if self._simple:
            return self._prepare_simple(panel, start_path, end_path)

        max_refs = default_max_refs()
        bites: list[RefBite] = []
        if self.project is not None:
            bites = assemble_refs(panel, scene, panels_dir, self.project,
                                  max_refs=max_refs, aspect=self.aspect_ratio)
        # Prefer the assembler's first-frame bite when it exists.
        has_assembler_frame = bool(bites and bites[0].role == 'first_frame')
        if not has_assembler_frame:
            first_bite = RefBite(tag="<IMAGE_0>", png=start_path,
                                 role="first_frame", name=start_path.stem, descriptor="")
            bites = [first_bite] + [b for b in bites if b.role != 'first_frame']
            logger.debug("    first frame re-pinned from run_all path: %s", start_path)

        # plan_clip applies the reference-mode cap once it knows whether references go out
        duration = _clamp_duration(panel.get('duration') or self.duration, self.model, using_references=False)
        # Item 5b (OpenRouter route): prose voice descriptors bound to
        # character <IMAGE_N> tags; empty list when nothing to resolve.
        voices = resolve_voice(panel, bites, getattr(self.project, 'character_info', {}) or {})
        # Item 8a: per-(scene, location) spatial map, computed once per run
        # and pasted verbatim as SPATIAL BLOCKING's first line.
        smap = self._spatial_map(scene, panel)

        reference_images = [b.png for b in bites if b.role != 'first_frame' and b.png]
        last_frame = end_path if end_path.exists() and self._send_last_frame else None

        # What the model will ACTUALLY accept. The screenwriter may ask for
        # 15 s, but reference mode caps at 10 s (measured 400), and some
        # models take no references at all.
        plan = plan_clip(
            model=self.model,
            requested_seconds=duration,
            resolution=self.resolution,
            aspect_ratio=self.aspect_ratio,
            n_reference_images=len(reference_images),
            wants_last_frame=last_frame is not None,
            wants_audio=track is not None)
        for note in plan["notes"]:
            logger.info("    [s%dp%02d] %s", scene_id, panel_index, note)
        if not plan["using_references"]:
            reference_images = []
        duration = plan["duration"]
        if os.getenv(LEAN_ENV) == LEAN:  # VIDEO_PROMPT=lean: change, keep, speech; same references
            voiced, _ = _without_voiceover(panel)
            prompt = lean_video_prompt(voiced, bites, simple_speech(voiced, getattr(self.project, 'character_info', {}) or {}),
                                       duration, scene, with_refs=plan["using_references"])
        else:
            prompt = build_video_prompt(panel, bites, voices, duration,
                                        spatial_map=smap,
                                        prompts=self.prompts, scene=scene)
        if self._to_track:  # one way to count references in the whole film: `Image 1` beside `Audio 1`
            prompt = re.sub(r'<IMAGE_(\d+)>', lambda m: f'Image {int(m[1]) + 1}', prompt)

        return {
            'start_path': start_path,
            'end_path': end_path if end_path.exists() else None,
            'last_frame': last_frame if plan["wants_last_frame"] else None,
            'reference_images': reference_images,
            'prompt': prompt,
            'duration': duration,
            'bites': bites,
            'plan': plan,
            'track': track,
            'asked': panel.get('duration') or self.duration,
        }

    def _prepare_simple(self, panel: dict, start_path: Path, end_path: Path) -> dict:
        """SIMPLE_PROMPT_ENV: the pre-3cb39d1 x.ai prompt and first frame, through OpenRouter."""
        plan = plan_clip(model=self.model,
                         requested_seconds=_clamp_duration(panel.get('duration') or self.duration,
                                                           self.model, using_references=False),
                         resolution=self.resolution, aspect_ratio=self.aspect_ratio,
                         n_reference_images=0)
        for note in plan["notes"]:
            logger.info("    [p%02d] %s", int(panel['panel_index']), note)
        voiced, _ = _without_voiceover(panel)  # NO_VOICEOVER=1: the voiceover goes to tts / dub
        return {
            'start_path': start_path,
            'end_path': end_path if end_path.exists() else None,
            'last_frame': None,
            'reference_images': [],
            'prompt': simple_video_prompt(voiced, simple_speech(voiced, getattr(self.project, 'character_info', {}) or {})),
            'duration': plan["duration"],
            'bites': [],
            'plan': plan,
        }

    def master_shot(self, scene: dict, panels_dir: Path,
                    out_dir: Path) -> Optional[Path]:
        """Item 8b: 2s (or the model's minimum) wide static-camera reference clip of the scene
        arrangement. First frame (the scene's first panel still) + location
        ref + in-frame character refs via the Item 2 assembler; the scene's
        landmark line; no dialogue, no acting. Skip-if-exists
        on re-run. DRY=1 dumps the prompt + payload instead of submitting.
        """
        scene_id = int(scene.get('scene_id', 0))
        panels = sorted(scene.get('panels', []), key=lambda p: p['panel_index'])
        if not panels:
            return None
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / f"master_{scene_id:03d}.mp4"
        if out_path.exists():
            logger.info("    [master s%03d] exists, skipping (delete it to "
                        "re-render).", scene_id)
            return None

        base = panels[0]
        seconds = _clamp_duration(MASTER_SECONDS, self.model)
        start_path = panels_dir / f"{scene_id:03d}_{base['panel_index']:02d}_static.png"
        if not start_path.exists():
            logger.warning("    [master s%03d] first panel still missing: %s",
                           scene_id, start_path)
            return None

        # Dominant location + in-frame characters across the scene.
        locs = [loc for p in panels
                for loc in (p.get('location_references') or []) if loc]
        loc = max(set(locs), key=locs.count) if locs else None
        variation = next((location_variation_key(p, loc) for p in panels
                          if loc in (p.get('location_references') or [])), None)
        chars: list = []
        for p in panels:
            for a in (p.get('state') or {}).get('actors') or []:
                slug = a.get('visual_ref') or a.get('name', '')
                if a.get('in_frame') and slug and slug not in chars:
                    chars.append(slug)
        master_panel = {
            'panel_index': base['panel_index'],
            'duration': seconds,
            'location_references': [loc] if loc else [],
            'location_variations': {loc: variation} if variation else {},
            'references': [],
            'state': {'actors': [{'name': c, 'visual_ref': c,
                                  'in_frame': True} for c in chars]},
            'dialogue': '',
            'voiceover': '',
            'motion_intent': 'Master shot: establish the scene arrangement '
                             'once, static camera, nobody performs.',
            'motion_prompt': 'Static wide shot of the full location with the '
                             'in-frame characters holding their positions; '
                             'only ambient life (breathing, micro-sway).',
            'visual_start': '[SCALE] WS 24mm eye-level cam@[center]\n'
                            'MASTER SHOT for editorial geography only; not a '
                            'story panel',
        }

        max_refs = default_max_refs()
        bites: list[RefBite] = []
        if self.project is not None:
            bites = assemble_refs(master_panel, scene, panels_dir, self.project,
                                  max_refs=max_refs, aspect=self.aspect_ratio)
        if not bites or bites[0].role != 'first_frame':
            bites = [RefBite(tag="<IMAGE_0>", png=start_path,
                             role="first_frame", name=start_path.stem,
                             descriptor="")] + \
                    [b for b in bites if b.role != 'first_frame']

        reference_images = [b.png for b in bites if b.role != 'first_frame' and b.png]
        plan = plan_clip(model=self.model, requested_seconds=seconds, resolution=self.resolution,
                         aspect_ratio=self.aspect_ratio, n_reference_images=len(reference_images))
        for note in plan["notes"]:
            logger.info("    [master s%03d] %s", scene_id, note)
        prompt = build_video_prompt(master_panel, bites, [], seconds,
                                    spatial_map=self._spatial_map(scene, master_panel) or None, prompts=self.prompts)
        prep = {
            'start_path': start_path,
            'end_path': None,
            'last_frame': None,
            'reference_images': reference_images if plan["using_references"] else [],
            'prompt': prompt,
            'duration': seconds,
            'bites': bites,
            'plan': plan,
        }
        if self._dry:
            self._dry_dump_master(scene_id, prep)
            return None
        return self._submit(prep, out_path, 0)

    def _dry_dump_master(self, scene_id: int, prep: dict) -> None:
        payload = build_video_payload(
            prompt=prep['prompt'], start_image=prep['start_path'], model=self.model,
            duration=prep['duration'],
            resolution=prep.get('plan', {}).get('resolution', self.resolution),
            aspect_ratio=prep.get('plan', {}).get('aspect_ratio', self.aspect_ratio),
            last_frame=None, reference_images=prep['reference_images'],
        )
        ts = datetime.now().strftime("%Y%m%d%H%M%S")
        manual_llm._OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        path = manual_llm._OUTPUT_DIR / f"master_s{scene_id:03d}_{ts}.md"
        path.write_text(
            "# GROK OPENROUTER DRY (master shot)\n\n"
            f"scene {scene_id}  |  duration={payload['duration']}s  |  "
            f"references: {len(payload.get('input_references') or payload.get('frame_images') or ())}\n\n"
            f"## REFS\n" + "\n".join(
                f"- {b.tag} ({b.role}) {b.name} -> {b.png}"
                for b in prep['bites'])
            + "\n\n## PROMPT\n" + prep['prompt']
            + "\n\n# PAYLOAD\n"
            + json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
            encoding='utf-8')
        logger.info("📝 DRY dump -> %s", path)

    def _dry_dump(self, scene_id: int, panel_index: int, prep: dict) -> Path:
        """DRY=1: write the exact prompt + request payload, call nothing."""
        payload = build_video_payload(
            prompt=prep['prompt'], start_image=prep['start_path'], model=self.model,
            duration=prep['duration'],
            resolution=prep.get('plan', {}).get('resolution', self.resolution),
            aspect_ratio=prep.get('plan', {}).get('aspect_ratio', self.aspect_ratio),
            last_frame=prep['last_frame'],
            reference_images=prep['reference_images'],
            **({'reference_audio': f'https://LINK-OPENED-FOR-THE-SHOOT/{link_name(track)}', 'generate_audio': True}
               if (track := prep.get('track')) else {}),
        )
        ts = datetime.now().strftime("%Y%m%d%H%M%S")
        manual_llm._OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        path = manual_llm._OUTPUT_DIR / f"grok-openrouter_s{scene_id:03d}_p{panel_index:02d}_{ts}.md"
        body = (
            f"# GROK OPENROUTER DRY\n\n"
            f"scene {scene_id} panel {panel_index}  |  duration={payload['duration']}s\n"
            f"references: {len(payload.get('input_references') or payload.get('frame_images') or ())}  |  "
            f"last_frame: {'YES' if prep['last_frame'] else 'no'}\n\n"
            f"## REFS\n" + "\n".join(
                f"- {b.tag} ({b.role}) {b.name} -> {b.png}" for b in prep['bites'])
            + "\n\n## PROMPT\n" + prep['prompt']
            + "\n\n# PAYLOAD\n" + json.dumps(payload, indent=2, ensure_ascii=False)
            + "\n"
        )
        path.write_text(body, encoding='utf-8')
        logger.info("📝 DRY dump -> %s", path)
        return path

    # ------------------------------------------------------------------
    # Generation
    # ------------------------------------------------------------------

    def _submit(self, prep: dict, out_path: Path, index: int) -> Optional[Path]:
        plan = prep.get('plan', {}) or {}
        resolution = plan.get('resolution', self.resolution)
        save_prompt(out_path, prep['prompt'])
        take = dict(model=self.model, seconds=prep['duration'], resolution=resolution, started=time.monotonic(),
                    n_images=1 + len(prep['reference_images']) + bool(prep['last_frame']))
        try:
            self._generate(prep, plan, out_path)
        except Exception as e:
            if not _job_file(out_path).exists():  # a job still running is logged when a later run brings its clip
                log_take(out_path, prep['prompt'], error=e, **take)
            raise
        log_take(out_path, prep['prompt'], **take)
        logger.info("[%02d] ✅ Saved: %s", index, out_path.name)
        return out_path

    def _generate(self, prep: dict, plan: dict, out_path: Path) -> None:
        video_bytes = self.llm.generate_video(
            prompt=prep['prompt'],
            start_image=prep['start_path'],
            last_frame=prep['last_frame'],
            reference_images=prep['reference_images'],
            duration=prep['duration'],
            resolution=plan.get('resolution', self.resolution),
            aspect_ratio=plan.get('aspect_ratio', self.aspect_ratio),
            poll_interval=self.poll_interval,
            timeout=self.timeout,
            job_file=_job_file(out_path),
            **({'reference_audio': prep['track_url'], 'generate_audio': True} if prep.get('track_url') else {}),
        )
        if out_path.exists():  # a retake: the old take leaves only once the new one is here
            keep_take(out_path)
        atomic_write(out_path, video_bytes)  # a killed write must not leave a clip that looks done
        _job_file(out_path).unlink(missing_ok=True)

    def animate(
        self,
        start_path: Path,
        end_path: Optional[Path],
        meta: dict,
        index: int,
        out_dir: Path,
    ) -> Optional[Path]:
        """Animate a single panel (blocking: submits, polls, downloads).

        Prompt is built from metadata alone (no scene context in this legacy
        entry point); run_all() is the refs-aware path.
        """
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = clip_path_for_panel(start_path, out_dir)

        if out_path.exists() and out_path.stat().st_size > 0:
            logger.info(f"[{index:02d}] ⏭️  Skipping: {out_path.name} already exists.")
            return out_path

        duration = _clamp_duration(meta.get('duration') or self.duration, self.model, using_references=False)
        prep = {'start_path': start_path, 'end_path': end_path,
                'last_frame': end_path if end_path and self._send_last_frame else None,
                'reference_images': [], 'prompt': build_video_prompt(meta, [], [], duration, prompts=self.prompts),
                'duration': duration,
                'bites': []}
        if self._dry:
            scene_id = meta.get('scene_id') or 0
            self._dry_dump(scene_id, meta.get('panel_index', 0), prep)
            return None

        try:
            return self._submit(prep, out_path, index)
        except Exception as e:
            logger.error(f"[{index:02d}] ❌ {e}")
            return None

    def _shortened(self, tasks: list) -> list[str]:
        """Clips the model cannot make as long as their panel was planned: its lines and actions would be squeezed."""
        return [f"S{sid} P{pid}: {asked:g} s planned, {prep['duration']} s made" for sid, pid, prep, _, asked in tasks
                if asked > prep['duration']]

    def run_all(
        self,
        metadata_path: Path,
        panels_dir: Path,
        out_dir: Path,
        scene_filter: int = None,
        panel_filter: int = None,
        force: bool = False,
        retake: bool = False,
        shorten: bool = False,
    ):
        """
        Batch-animate all panels from animation_metadata.json.

        Reads *_static.png panel images, assembles refs + structured prompt
        per panel (Items 2-3), and runs up to batch_size video jobs
        concurrently (each job blocks on its own submit/poll/download cycle).
        A clip that exists is skipped; retake shoots it again and moves the old one to clips/takes/.
        A clip the model makes shorter than its panel stops the run before anything is paid for, unless `shorten`.
        VOICE_TRACK=1 shoots each clip to its recorded lines; a line not recorded stops the run before anything is paid for.
        With DRY=1, writes prompt+payload dumps and performs no API calls.
        """
        if self._to_track and (self._simple or not caps_for(self.model).plays_track):
            able = ', '.join(slug for slug, caps in MODELS.items() if caps.plays_track)
            raise RuntimeError(f'{VOICE_TRACK_ENV}=1 needs a model that plays a ready dialogue track ({able}), not {self.model}, '
                               f'and no {SIMPLE_PROMPT_ENV}=1')
        out_dir.mkdir(parents=True, exist_ok=True)

        metadata = json.loads(metadata_path.read_text(encoding='utf-8'))
        tasks = []
        failures: list[tuple[str, BaseException]] = []
        unvoiced = []

        for scene in sorted(metadata.get('scenes', []), key=lambda s: s['scene_id']):
            scene_id = scene['scene_id']
            if scene_filter is not None and scene_id != scene_filter:
                continue
            for panel in sorted(scene.get('panels', []), key=lambda p: p['panel_index']):
                panel_id = panel['panel_index']
                if panel_filter is not None and panel_id != panel_filter:
                    continue
                if qa_failed(Path(panels_dir) / f"{scene_id:03d}_{panel_id:02d}_static.png", force):
                    continue
                out_path = out_dir / f"clip_{scene_id:02d}_{panel_id:03d}.mp4"
                if not retake and out_path.exists() and out_path.stat().st_size > 0:
                    logger.info(f"SKIPPED {out_path.name}")
                    continue
                try:
                    prep = self._prepare(scene, panel, Path(panels_dir))
                except RefResolutionError as e:  # its panel alone: the others still animate
                    failures.append((out_path.name, e))
                    logger.error(f"❌ {out_path.name}: {e}")
                    continue
                except TrackError as e:
                    unvoiced.append(f'S{scene_id} P{panel_id}: {e}')
                    continue
                if prep is None:
                    continue
                tasks.append((scene_id, panel_id, prep, out_path, prep.get('asked') or panel.get('duration') or self.duration))

        if unvoiced:
            raise RuntimeError(f'{len(unvoiced)} clip(s) have no dialogue track; nothing was shot:\n   ' + '\n   '.join(unvoiced))

        total = len(tasks) + len(failures)

        if not total:
            logger.info("No panels to animate.")
            return

        if short := self._shortened(tasks):
            told = (f"{self.model} makes {len(short)} clip(s) shorter than planned (the screenplay was timed for a model "
                    "with longer ones):\n   " + "\n   ".join(short))
            if not (shorten or self._dry):
                raise RuntimeError(f"{told}\n   Nothing was shot. Shorten or split those panels, pick another AI_VIDEO_MODEL, "
                                   "or accept the shorter clips with SHORTEN=1 (--shorten)")
            logger.warning(f"⚠️  {told}")

        if self._dry:
            for scene_id, panel_id, prep, *_ in tasks:
                self._dry_dump(scene_id, panel_id, prep)
            logger.info("📝 DRY: %d panel dump(s) written, no API calls.", len(tasks))
            _raise_failed(failures, total)
            return

        logger.info("🎬 Animating %d panel(s), %d concurrent job(s)...",
                    len(tasks), self.batch_size)
        fatal = threading.Event()

        def job(prep, out_path, i):
            if fatal.is_set():
                return None
            try:
                return self._submit(prep, out_path, i)
            except (SystemExit, KeyboardInterrupt):
                fatal.set()  # set by the worker: the main thread is too late to stop the next submit
                raise

        tracks = [prep['track'] for _, _, prep, *_ in tasks if prep.get('track')]
        with public_links(tracks) as links, ThreadPoolExecutor(max_workers=self.batch_size) as executor:
            for _, _, prep, *_ in tasks:
                prep['track_url'] = links.get(prep.get('track'))
            futures = {
                executor.submit(job, prep, out_path, i): out_path
                for i, (_, _, prep, out_path, _) in enumerate(tasks)
            }
            for future in as_completed(futures):
                out_path = futures[future]
                exc = future.exception()
                if exc is None:
                    continue
                if not isinstance(exc, Exception):
                    # SystemExit/KeyboardInterrupt must stop the run, not be
                    # downgraded to a log line.
                    raise exc
                failures.append((out_path.name, exc))
                logger.error(f"❌ {out_path.name}: {exc}")

        _raise_failed(failures, total)

        logger.info(f"\n✅ Done. Clips in {out_dir}/")
