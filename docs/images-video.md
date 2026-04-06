# Panel images and video

**Contents**: [Commands](#commands) · [Reference resolution](#reference-resolution) · [Panel QA loop](#panel-qa-loop) · [Clips](#clips) · [Video prompt](#video-prompt-libanimationprompt_builderpy) · [Post-production](#post-production)

## Commands

| Command | What it does |
|---------|--------------|
| `storyboard [scene] [panel]` | Renders scene grids or single panels. |
| `panel-by-panel-with-qa <scene\|all> [panel]` | Renders, judges and refines each panel, up to `--max-attempts` (3; Makefile 2), against `--threshold` (5; Makefile 7): [Panel QA loop](#panel-qa-loop). Exits non-zero if any panel failed. `--max-attempts 0` only renders: no record, not a failure. |
| `rebuild-storyboard` | Rebuilds grids from `panels/`. |
| `contact-sheet [scene]` | Per scene: its panels in order on `scene_NNN_contact_sheet.png`, each prop's stated condition and hand in the caption: compare sails, sides and hands before paying for clips. `panel-by-panel-with-qa` writes it at the end of a whole scene. |
| `check-clips [scene] [--language ru]` | Finished clips against their lines (`post/clip_check.py`, Whisper): lines not heard, words nobody wrote, and `clips/check/scene_NNN_lips.png`, frames of whoever must keep their lips closed while another speaks. No model judges them. |
| `sheets-sketch-background-render [scene]` | Per scene: three grids side by side (blocking sketches, backgrounds as the render gets them: a view, its variation or a plate, panels), a panel in the same cell of each. |
| `full-frame --scene N --panel N [--aspect-ratio 16:9]` | Re-renders a panel at a wider aspect. |
| `render-variations [scene\|all] [--views used\|all\|refs] [--write] [--force]` | Reports or generates location view variants (season, weather, time, density, damage); see [bible-and-refs.md](bible-and-refs.md#location-render-variants). |
| `extra-panel` | An extra shot not in the screenplay. |

## Reference resolution

Panel render, scene grids, QA, edit and blocking-sketch A/B packs resolve refs through one resolver (`lib/studio/refs/ref_resolver.py`):

- `resolve_panel_refs(panel, scene, project, purpose)` returns the panel's refs most needed first (`_by_importance`: its place, whom or what it focuses on, its other people, a composite inset, other views, props, the extra view (kind `extra`, [blocking.md](blocking.md)), at most one `prior_shot` details ref), keeping base ref names. A location variation swaps the PNG for its variant; a missing, stale or failed variant raises `MissingRefAsset` unless `AI_VARIANT_FALLBACK=1` explicitly falls back to the base (marked in `info['variation_fallback']`). A fitting 2× zoom and, with `AI_PLATES=1`, a plate swap it too ([places.md](places.md#plates)).
- **A vehicle by its bare name** (`_panel_ref`): `Suzuki-Motorcycle` with no ref of that name takes `Suzuki-Motorcycle-Exterior`, except in a panel shot inside that vehicle.
- **Limit** (`render_utils.within_limit`, `AI_IMAGE_MAX_REFS`): the blocking sketch goes before the refs, and what is over the limit is cut from the end before the images are numbered; a person or prop cut keeps its description as a line under `NO REFERENCE IMAGE`.
- `resolve_scene_refs(scene, project, purpose)` resolves refs across a scene for grids and rejects conflicting base/variant/inset uses of one ref. Per-panel prior-shot refs and extra views are not included in a shared grid.
- **Prior shot** (`ref_resolver.select_prior_shot`): the scene's approved panel (`accept-panel --reference`), else an earlier panel of the scene, as a details-only reference; the rules are in [bible-and-refs.md](bible-and-refs.md#panelplace-details-continuity-prior-shot).
- Variant labels (`VARIATION ...`), inset labels (`INSET REFERENCE ...`) and prior-shot labels (`PRIOR SHOT — DETAILS REFERENCE ...`) differ from base labels so the render/QA/edit prompts know which asset they see. `unrendered_views` checks `location_references`, `extra_location` and `composite.inner_ref`.
- A look the panel's action changes (`ledger.end_look`) is a video ref of role `end_look`, after the people in the budget and before the things the camera pans to (`off_prop`): the clip starts in the still's look and ends in it. Without a PNG it is dropped, never replaced by the base.
- Outside the resolver: the first panel of a later scene, and its grid, also get the previous scene's last panel, for the cast's look (first render only).
- Video refs (`lib/animation/refs.py`) take a location's variant through `ref_resolver.location_variant`, under the same missing-variant rule: the panel's clip fails, the rest animate, the run exits non-zero. A varied panel gets no extra turn views, and Veo no view of its place: neither looks up a variant, and the base view would show the wrong state. A composite's inner ref is not sent: the first frame already shows it.
- **Reference weight** (`openrouter._compact`): a reference image over `REF_IMAGE_BYTES` (1.5 MB) without transparency is sent as JPEG (quality 92): OpenRouter refuses more than 30 MB of images per request (413). Video references too (`build_video_payload`); the image an edit changes, and the frames a clip starts and ends on, go as they are. A video submit waits `VIDEO_SUBMIT_TIMEOUT` (180 s): it uploads every image.

## Panel QA loop

```mermaid
flowchart TD
    render[Render the panel] --> judge[Judge scores and names defects]
    judge --> gate{"Score gate, in code"}
    gate -->|pass| keep[Keep the best image]
    gate -->|fail| left{Attempts left?}
    left -->|no| failed[Keep the best image, panel failed, exit non-zero]
    left -->|yes| fix{Fix choice}
    fix -->|small defects| edit[Targeted edit]
    fix -->|scale, blocking or many defects| regen[Re-render under a MUST brief]
    edit --> judge
    regen --> judge
    edit -.->|rejected or no better| regen
```

### Judging

- **Pass/fail is computed in code** (`qa_gate.apply_score_gate`). A panel fails on any of:
  - fidelity or character consistency below `--threshold`;
  - dramatic intensity below `min(threshold, qa.drama_floor)`;
  - a judge fail backed by an artifact;
  - a `[CRITICAL]` or `BLOCKING:` artifact.
- A panel the judge calls `shot_impossible` is not gated: it passes, its reason in the log, and needs its screenplay rewritten.
- **What the judge sees** (`critic._qa_sketch`): the refs (`critic.capped_refs`: 6, one slot kept for the place; inset, extra view and prior shot on top), then the panel's blocking sketch as geometry truth, then the panel, plus earlier fixes and how they ended. The prompt is in tagged blocks (`<scoring>`, `<blocking>`, `<task>`, `<scene>`, `<previous_panels>`, `<panel>`); only a car's verdict has `seats_seen` (`critic.without_seats`).
- **Nobody in frame** (no actor `in_frame`): only fidelity gates; the judge gets `qa_gate.NOBODY` (character consistency 10, an atmospheric panel is not failed on drama), and a style's `qa.md` scores character consistency 10, not 0, there.
- **Unexplained low scores**: a sub-pass score with no named defect goes back to the judge once (`qa_gate.UNEXPLAINED_QUESTION`). If the answer still names none, the panel is re-rendered.
- **Missing scores** (`qa_gate.unscored`): a verdict without a gating score is asked for again once, then is an `api_error`: never a pass.
- **Render and QA prompts** (`panels._build_panel_prompt`, `critic` judge): the frame text loses the own lines (ACTOR, and PROP lines of what they carry: `prompt_builder.own_line`) of whom the blocking framed out, as the clip's does (`prompt_builder.without_unseen`), and of a card drawn as a person whom no actor wears (`prompt_builder.unlisted`, reported by `panel_lint.visual_issues`); both list `FAR FIGURES`. A clip sends no reference image for a `far_refs` person (`refs._character_region_slugs`) and lists them as `FAR FIGURES`, kept as `<IMAGE_0>` draws them (`prompt_builder.far_figures`).

### Fixing

- **Fix choice** (`editor.refine_plan`): the judge's `fix_action` decides; code overrules only toward a re-render. Up to `MAX_PANEL_EDITS` (3) `edit_instructions` ops make a targeted edit: the ops alone, under a keep-everything-else lock, with only the refs they name and the prior shot. A re-render is forced by:
  - a hard scale or `BLOCKING:` artifact, or a shot-scale or framing defect (`editor._regen_reason`);
  - fidelity < 3;
  - more ops than the edit limit.
- **Re-render** (`editor.regen_brief`, `_regenerate_t2i`): the panel's own render prompt under a MUST brief, placed first and checked again last. The brief holds:
  - the shot size and the not-drawn people;
  - the seat gate's seats;
  - the judge's `must` end states.

  "remove X" becomes X not in frame. A change phrased against the failed panel is dropped and logged. Artifact text never enters a prompt; only a free-text edit sees artifacts (`editor.edit_correction`).
- **Attempts**: a refinement never replaces a better earlier attempt. A rejected or non-improving edit escalates to a re-render. `refinements` records each action and whether it was kept. An edit whose call fails is re-rendered in the same attempt. A refine that still raises (a failed re-render, an empty image) costs its attempt only and is listed in `refine_errors`.

### Files and re-runs

- **Results** go to `panels/NNN_PP_static.qa.json`, holding the kept image's scores, artifacts, `seats_seen` and fix (`must`, `not_in_frame`).
- **`--skip-existing`**: passed, unchanged panels are skipped; existing panels that never passed skip the first render and go to the judge; one that fails is refined as usual. To force a re-render of a passed panel, move its PNG and `.qa.json` aside. `accept-panel SCENE PANEL` writes a person's word over the judge's (status `accepted`): the panel counts as passed while its PNG stays the same.
- **One run per scene**: `panel-by-panel-with-qa` holds `panels/.scene_NNN.lock` (`storyboard._scene_lock`); a second run skips a held scene and exits non-zero.
- **Open gate** (`AI_SKETCH_CROP`, [environment.md](environment.md)): a gated render keeps its uncropped image as `panels/NNN_PP_static.gate.png` (`blocking_sketch.gate_path`); a re-render or promoted refinement of the panel drops it.

- **Two levels** (`qa_gate.VIEWER_LEVEL`): the judge marks `[OFF-PLAN]` what only the sketch, the blocking or the text shows, and scores `viewer_fidelity` without it. A panel that fails only so (`viewer_ok`) is refined like any other, then recorded as `off-plan`: it is no failure of the run and its clip may be shot; only `failed` blocks it. `--skip-existing` judges and refines it again: accept it to stop that.
- **No layout** (`render_utils.require_layouts`): people in a room or outdoor place without `anchor_points` exit 2 before the first panel; `--allow-missing-anchors` (`ALLOW_MISSING_ANCHORS=1`) renders them, placed by the model.

## Clips

`animation <veo|grok|grok-openrouter>` runs image-to-video per panel. Each provider:

- skips a panel whose `.qa.json` says `failed` (`animation.base.qa_failed`); `--force` (`FORCE=1`) animates it; a clip that exists is skipped either way, unless `--retake` (`RETAKE=1` with `SCENE=N`; grok-openrouter) shoots it again: the old one moves to `clips/takes/clip_SS_PPP.N.mp4` once the new one is here;
- writes the latest take's exact prompt to `clips/clip_SS_PPP.prompt.txt`;
- sends, when its camera pans (`blocking.pans`, `grok-openrouter`), the picture of a thing out of the first frame that the action reaches (`refs._off_props`);
- appends every paid attempt to `clips/takes.jsonl` (model, seconds, images, estimated cost (`null` without a price in `capabilities.MODELS`), status, prompt).

- stops before submitting when the model would make a clip shorter than its panel, and lists them (grok-openrouter); `--shorten` (`SHORTEN=1`) agrees to it.

These files are a report only: the next take is rebuilt from metadata.

**A paid job survives an outage** (`OpenRouterLLM.generate_video`): polling and download wait out dropped connections up to the job's timeout; the job is kept in `clips/clip_SS_PPP.job.json` until its clip is saved, and the next run that sends the same payload resumes it. A submit whose reply was lost is not repeated: it may be running, and only the activity page of openrouter.ai tells.

`grok-openrouter` runs any OpenRouter video model (`AI_VIDEO_MODEL`); `capabilities.plan_clip` fits each clip to it. A clip with references or a voice track sends the still as its first input reference (`openrouter.build_video_payload`), so its opening frame follows the still but is not pinned to it; only a clip with neither pins it (`frame_images`), and a model with `supports_frame_images=False` (`meta/muse-video-2`: 4–30 s, held to 15; 720p only) never does.

## Video prompt (`lib/animation/prompt_builder.py`)

`grok-openrouter` gets all of this in the full prompt; the lean and simple ones leave out `without_unseen` and `FAR FIGURES`. `veo` and `grok` get the full prompt from the panel's metadata alone: no references named, resolved voices, scene context or landmarks, and no lean or simple prompt. Veo still sends the ref PNGs a model picks for the panel (`VeoAnimator._need_references`), the still then a reference too.

### Blocks, in brief

- **Opening**: every prompt carries `prompt_builder.SFX_ONLY` near the top: first in lean, after the STYLE PREFIX in full, after the prohibitions in simple.
- **FORMAT MODE** holds the first frame's exposure, ECU framing and Static framing.
- **CAMERA** opens with `Camera move:` from `movement_intent` (`CAMERA_MOVES`), then `lights_and_camera`.
- **SCENE CONTEXT** gives place and logline, names the turn only on the turn panel (`_scene_setup`), and gives both edges of the emotional beat (`EMOTION_RANGE`).
- **ACTIVE REFERENCES** use `video_visual_desc` (`refs._descriptor_for`). They do not restate Pass 1A's pose.
- **SPATIAL BLOCKING** starts with the place's landmarks (`build_spatial_map`).
- **MOTION ANCHORS** (full and lean prompts) says where each place the motion names is as the clip opens, or the way there when it is out of frame ([blocking.md](blocking.md)). It, SPATIAL BLOCKING, LOCATION MAP, ACTION TIMING and BACKGROUND MOTION name a bracketed anchor in plain words (`plain_anchors`): an id in brackets reads as lettering. A bare id stays as written, in the legend too.
- **LOCATION MAP** keeps only travelling `motion_action` clauses (`_TRAVEL`) and the panel's `screen_directions`.
- **Other blocks**:
  - PHYSICS RULES names footfall only when someone walks.
  - The STYLE PREFIX keeps whole sentences within 1400 characters and drops image-only and camera lines.
  - There is no ACTING block: habits reach the video only through `motion_prompt`.
- **Cleaning**: `motion_prompt` loses screenplay notes (`clean_motion`).

### Who moves and who does not

- **POSITIVE LOCKS**:
  - keep `in_frame=false` actors out, unless the clip lets them in through `screen_directions`, the end frame or the motion (`enters`, `off_screen`); someone the blocking placed out of frame (`pos`) enters only by `screen_directions` or an end frame whose start frame does not draw them, and their ACTOR lines, the clauses they lead in the motion, the intent and CONTEXT, and a rack focus that ends on them leave the prompt (`without_unseen`);
  - an off-screen voice (a speaker the clip does not show, or a label marked `Voice (male, off-screen, from the roof)`: `utils.off_screen_source`) is spoken from its source while the lips in frame stay still; the mark beats `in_frame`, unless the panel camera sees their lips (`lips` is `seen`; `utils.heard_only`, `voices.resolve_voice`);
  - a Silence lock with no speech, and a Lip lock with only off-screen speakers;
  - keep each boat of `panel.boats` as `<IMAGE_0>` shows it, unless the action moves it;
  - no camera motion of their own.

Off-frame fixtures and far figures are blocking's: [blocking.md](blocking.md#who-and-what-gets-drawn).

### Speech and voice

- **Speech**:
  - One line per speaker (`utils.speaker_lines`).
  - Laughter and stage marks become delivery cues (`utils.delivery`); a line of only a sound has no speaker: `dub` and `voiceover` skip it, `tts speech` exits 1 on it.
  - A speaker binds to the ref their nick names (`cast.person`) and gets its `voice`. An unbound nick is never given the narrator's voice.
  - A speaker the clip does not show speaks off-screen (`kind: off_screen`).
  - **Lips** (`actors[].lips`, `annotation.lips`): how the panel camera sees each person speak: `seen`, `far` (too small), `away` (turned from the lens), `faceless` (the card's `faceless`). An `away` or `faceless` speaker is heard, not seen speaking (`utils.LIPS_HIDDEN`), in the video prompt and in `check-clips`; a `far` one still speaks on screen, unless the label is marked off-screen.
  - **Voiced again later** (`POST_VOICE=1`, grok-openrouter; `voices.post_voiced`): the prompt keeps only the lines a face in frame is seen to say, with their seconds (`utils.speech_schedule`, `prompts.LINE_PAUSE` between two); the others' lines and the voiceover leave it, since the model gives a line it hears to whoever is on screen.
  - **Shot to recorded speech** (`VOICE_TRACK=1`, grok-openrouter; `voice_track.voiced_to_track`): for a model that plays a ready track (`capabilities.plays_track`).
    - The recordings are `cinematic_render/voiceover/lines/SS_PPP_N.mp3` or `.wav`, N the line's place among the panel's dialogue lines with words; letters may follow it (`01_002_3G.mp3`), and a file put there by hand is used before the one `voice-lines` wrote. The voiceover (`SS_PPP_vo.mp3`) is not counted or sent: it is laid over the film. `voice-lines` records them all.
    - They become one track, `voiceover/tracks/clip_SS_PPP.mp3`, sent as `Audio 1`; the prompt says who is heard when and whose lips move (`prompt_builder.track_speech`) and names references `Image 1`, `Audio 1`.
    - The clip is as long as planned, longer when the speech needs it. A line not recorded, or speech longer than the model's clip (15 s on `wan-3.0`, its limit for reference audio), stops the run before anything is paid for.
    - OpenRouter takes audio by public link only: `public_link.public_links` serves these tracks alone, through ngrok, while the clips are shot.
- **Voice** (`voices.resolve_voice`): a variation speaks with its base card's voice. A line's gender tag beats `voiceover_settings`, which is used only when it names that speaker. A ref's stated age beats the screenplay's (`voices.ref_look`). A clip holds at most `SPEAKER_LIMIT` (3) voices; a fourth speaker stays silent, with a warning.

## Post-production

| Command | What it does |
|---------|--------------|
| `autocut` | trims clips against the panel metadata, into `cut/` |
| `voice-lines` | records the screenplay's lines, the narrator's too ([below](#recorded-lines)) |
| `voiceover`, `tts` | writes the voiceover script; generates speech or sound effects |
| `dub`, `duck` | dubs a video; lowers its audio under the dubbed track |
| `srt`, `dynamic-subtitles` | transcribes with Whisper (split at sentence ends); burns karaoke subtitles |
| `suno-prompt`, `summary` | music prompt; context for the next chapter |
| `imgedit` | edits an image |
| `quick-play` | multi-ref clip plan |
| `master-shot` | experimental static scene clip |

### Recorded lines

`voice-lines [scene] [panel]` voices `animation_metadata.json` before the shoot (`DRY_RUN=1` lists the lines, voices and characters to pay for and sends nothing; `VOICE_SAMPLES=file` names another `list.json`); files are in `cinematic_render/voiceover/`:

- **`list.json`** (`voice_lines.load_voices`): `{"model", "voices": {"Геракл": {"voice": "bill"}, "Narrator": {…}}, "stress": {"бешеный": "бе́шеный"}}`. A name is any `cast.person` knows. Without the file a template is written. A speaker without a voice stops the run before anything is sent.
- **`lines.json`**: each line's tone and marked text, written by the text model scene by scene (`voice_markup.mark_up`) and refused when a word differs or, in Russian, has no stress mark or an «е» for «ё» after a preposition (`issue`); after `ATTEMPTS` (3) refusals it is recorded as the screenplay has it, with a warning. The user edits it; a changed screenplay keeps the edits of the lines it still has (`with_edits`).
- **`takes/`**: paid recordings under the hash of model, voice, tone and text: the same request is never paid for twice, even when the line moves to another panel. `FORCE=1` records again, the old take goes to `takes/old/`.
- **`lines/`**: the takes under their place in the film, `SS_PPP_N.mp3` and `SS_PPP_vo.mp3`. A recording put there by hand is left alone.
- **Word check** (`voice_takes.misread`, Whisper `small` unless `AI_WHISPER_MODEL`): a doubled, extra, missing or other word is recorded again, up to `TRIES` (3) takes in all, and the nearest is kept, its doubt logged; a word only spelled otherwise is told in the log. Nothing checks the stress by ear.
- Exit codes: 1 no voice or no screenplay, 2 some lines not recorded.

**`duck`** lowers the video's audio under speech (`--duck-db`, -15 dB) and mutes it over panels whose `sound_design` asks for silence (`ducking.SILENCE_RE`), with 0.4 s fades (`SILENCE_FADE_MS`):

- The windows come from the cut: autocut's `cut/` clips, else `clips/`, laid end to end at their probed lengths.
- The lower gain wins (`combine_gains`).
- `--no-silence-windows` turns the silence windows off.
