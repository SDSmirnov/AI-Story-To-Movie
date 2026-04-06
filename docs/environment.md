# Environment variables

How a variable reaches the CLI:

- **Shell or `.env`** (Docker): any variable below.
- **`make VAR=value`**: any variable below.
- **Set in a project `Makefile`**: only the exported ones reach the CLI: every `AI_*`, `TARGET_LANGUAGE`, `OPENCODE_SERVER_PASSWORD`, `VIDEO_PROMPT_SIMPLE`, `NO_VOICEOVER`, `POST_VOICE`, `VOICE_TRACK`, `WARN_SPEECH` and `WRITE_FAST_PLAY_YOUNG`. Add `export` for the rest.

Switches are on at `1` unless a value is named. `.env.example` lists every variable with its code default; a new one goes there too.

## API keys

| Variable | Needed for |
|----------|-----------|
| `OPENROUTER_API_KEY` | `--llm openrouter` (default of both the CLI and the Makefile) |
| `IMG_AI_API_KEY` (or `GOOGLE_API_KEY`) | `--llm gemini`, Veo |
| `XAI_API_KEY` | `animation grok` |
| `ELEVEN_API_KEY` | `tts sfx` |

## Models

The Makefile sets cheaper models than the code's own defaults.

| Variable | Code default | Makefile default | Used by |
|----------|--------------|------------------|---------|
| `AI_TEXT_MODEL` | `google/gemini-4-hydrogen` | `deepseek/deepseek-v4.1-flash-1214` | text calls under `--llm openrouter` |
| `AI_QA_MODEL` | see below | `deepseek/deepseek-v4.1-flash-1214` | judges |
| `AI_IMAGE_MODEL` | `google/gemini-nano-banana-2.1` | `meta/muse-image-2` | renders and edits |
| `AI_IMAGE_FALLBACK_MODEL` | none | `google/gemini-nano-banana-2.1` | asked once for a render or edit the image model's content filter refused (OpenRouter), under its own filter |
| `AI_GEMINI_MODEL` | `google/gemini-3.8-flash` | – | `--llm gemini` |
| `AI_VIDEO_MODEL` | `x-ai/grok-imagine-video-1.5` | `alibaba/wan-3.0` | `animation grok-openrouter`; the known models and their limits are `capabilities.MODELS` |
| `AI_TTS_MODEL` | `google/gemini-3.8-flash-tts` | same | `tts speech`, `voiceover`, `dub` |

- **Judge without `AI_QA_MODEL`**: `autocut` uses the text model; `room-views`, `render-variations` and `panel-by-panel-with-qa` use `google/gemini-3.8-flash` (`project.QA_JUDGE_MODEL`).
- **Anchor reading**: `room-views` reads anchors from the truth images with the text model, or with `QA_JUDGE_MODEL` when OpenRouter's listing gives the text model no image input (`common._make_anchor_llm`, `text_models.sees_images`).

## Reasoning

| Variable | Default | Applies to |
|----------|---------|------------|
| `AI_TEXT_REASONING_EFFORT` | the model's default | text calls: `low`, `medium` or `high` (OpenRouter `reasoning.effort`, Gemini `thinking_level`, `openai-compat` `reasoning_effort`), or under `opencode` any variant the model lists (`none`, `xhigh`, `max`, …; the warning for an unlisted one names them; needs `AI_TEXT_LLM_MODEL`). `bible`, `logic` and `split-book` keep their own thinking caps on OpenRouter. Thinking counts against the reply budget. A model that rejects it is called without it |
| `AI_QA_REASONING_EFFORT` | `medium` | room and panel judges |
| `AI_IMAGE_REASONING_EFFORT` | `medium` | renders and edits (OpenRouter chat `reasoning.effort`, Gemini `thinking_level`; not the OpenRouter Image API) |

- `''` turns either off. An image model that rejects the effort is retried without it, and the backend stops sending it (`BaseLLM._with_image_reasoning`).

## Screenplay

| Variable | Default | Effect |
|----------|---------|--------|
| `TARGET_LANGUAGE` | `English` | language of dialogue, voiceover and captions |
| `WRITE_FAST_PLAY_YOUNG` | off | `screenplay` and `scenes` in one pass: no script critic, editor or corrective retries ([screenplay.md](screenplay.md#fast-play)) |
| `AI_EPISODES_COUNT` | style | arc length of `long_arc` (2 or 3) |
| `AI_AUTO_PLAN_ANCHORS` | off | plans missing anchors before the screenplay instead of exiting 2 (`--plan-missing-anchors`) |
| `WARN_SPEECH` | off | Pass 3 logs dialogue whose words the source mostly lacks (`panel_lint.motion_notes`); never retried, as the screenplay may adapt replies |

## Run control

| Variable | Default | Effect |
|----------|---------|--------|
| `AI_CONCURRENCY` | `10` | text workers |
| `AI_IMAGE_CONCURRENCY` | `5` | image workers |
| `AI_LOG_LEVEL` | `INFO` | the console's log level; `project_debug.log` in the project gets every message, debug ones too |
| `AI_REF_DIR` | `ref_thriller` | reference folder |
| `AI_SEED` | `21` | generation seed; `AI_SEED_STRICT=1` sends the same one every call |
| `AI_FACE_SEED` | `0` | a new value re-deals character looks and rewrites every character ref |
| `AI_LLM_TRACE` | `.llm_trace/requests.jsonl` | request trace; `''` turns it off |

- **Trace** (`lib/llm/trace.py`): OpenRouter chat, Image API and video-submit calls, one JSON line per `request` (`data` = payload, `schema`) and `response` (`status`, `data` or `error`), paired by `id`; base64 media is cut to `<mime, N bytes>`. Speech is not traced.
- **`make llm-stats`** sums the trace per model: calls, errors, unanswered, seconds waited (summed over parallel calls), the longest call, tokens and `usage.cost`.

## Images

| Variable | Default | Effect |
|----------|---------|--------|
| `AI_ASPECT_RATIO`, `AI_IMAGE_SIZE` | style | override the style's `config.json` |
| `AI_REF_ASPECT_RATIO` | style | reference images |
| `AI_PANEL_IMAGE_SIZE` | style | single-panel renders |
| `AI_IMAGE_MAX_REFS` | `10` | images one panel, grid or edit request sends, the sketch and an edit's source counted ([images-video.md](images-video.md#reference-resolution)) |
| `AI_VARIANT_FALLBACK` | off | a missing, stale or failed location variant uses the base view instead of failing ([bible-and-refs.md](bible-and-refs.md#location-render-variants)) |

## OpenRouter and Gemini

| Variable | Values | Effect |
|----------|--------|--------|
| `AI_IMAGE_BACKEND` | `auto` (default), `chat`, `image` | which API renders images |
| `AI_ROUTING_SORT` | `price`, `throughput`, `latency` | provider choice |
| `AI_ROUTING_ORDER` | provider list | provider order |
| `AI_ROUTING_MODEL_SUFFIX` | `:floor`, `:nitro` | appended to the model name |
| `AI_MIN_BACKOFF` | seconds | shortest retry wait; set 5 for free models |
| `AI_SAFETY_LEVEL` | `default` | restores the Gemini SDK's safety defaults (otherwise permissive) |

`AI_IMAGE_BACKEND=auto` routes by OpenRouter's Image API listing (`lib/llm/image_models.py`, `/api/v1/images/models`, cached a day in `~/.cache/ai-microdrama-factory/`):

- A listed model goes to the Image API, except `image_models.CHAT_FIRST` (the Gemini image models, served on both).
- An unlisted one tries chat; a 404 sends it to the Image API for the rest of the run.
- Image API payloads are cut to the listing's `supported_parameters` (`image_models.fit`): reference count, resolution, enums.

## Text-only backend (`lib/llm/text_only.py`)

Sends `make_json` / `make_text` to a local or third-party server. Images, vision judges, speech and video stay on `--llm`. Ignored under `--llm debug` and `manual`.

| Variable | Default | Effect |
|----------|---------|--------|
| `AI_TEXT_LLM` | unset (`--llm`) | `opencode` or `openai-compat` |
| `AI_TEXT_LLM_MODEL` | server default (opencode) | `<provider>/<model>` for opencode; required for openai-compat. Not `AI_TEXT_MODEL`, which judges still read |
| `AI_OPENCODE_URL` | `http://127.0.0.1:4096` | opencode server |
| `OPENCODE_SERVER_PASSWORD` | – | same value as for `opencode serve` |
| `AI_TEXT_BASE_URL` | – | openai-compat server, e.g. `http://localhost:11434/v1` |
| `AI_TEXT_API_KEY` | – | openai-compat key |
| `AI_TEXT_RPM` | `60` | requests a minute |
| `AI_TEXT_TIMEOUT` | `600` | seconds to wait for the reply |
| `AI_TEXT_STREAM` | off | openai-compat streams the reply (SSE, `stream_options.include_usage`), so the timeout bounds the wait between chunks; the trace logs the joined reply |
| `AI_TEXT_STREAM_DEBUG` | off | streams and echoes the text to stdout (parallel calls interleave) |

- **opencode** takes only a prompt: the system prompt and schema are inlined, top-level `required` keys are checked and re-asked. Sessions run in an empty temp dir, since opencode would load `AGENTS.md` / `CLAUDE.md`.
- **openai-compat** sends `response_format` json_schema and no `max_tokens`.
- Requests and replies go to `AI_LLM_TRACE` (opencode: `generate` only, not session calls).
- `logic` and `bible` cache keys ignore the model: after switching use `LOGIC_FORCE=1` / `BIBLE_FORCE=1`.

## Blocking and sketches

| Variable | Default | Effect |
|----------|---------|--------|
| `AI_BLOCKING` (old name `AI_CAR_BLOCKING`) | `sketch` | `sketch` = text block and 3D sketch, `text`, `off` |
| `AI_DRIVE_SIDE` | `lhd` | `lhd` or `rhd`; a vehicle card's `drive_side`, else the side its text names, wins |
| `AI_PANEL_ANCHOR_BLOCK` | on | `0` drops the anchor block from panel render and QA prompts |

## Audio and video

| Variable | Default | Effect |
|----------|---------|--------|
| `NO_VOICEOVER` | off | every video prompt drops the off-screen voiceover and its voice line, for voicing with `tts` / `dub` (`prompt_builder._without_voiceover`) |
| `POST_VOICE` | off | `grok-openrouter`: the prompt keeps only the lines a visible mouth says, with their seconds, for clips voiced again later (`voices.post_voiced`) |
| `VOICE_TRACK` | off | `grok-openrouter` with `alibaba/wan-3.0` or `alibaba/happywan`: each clip is shot to its recorded lines (`voice_track`, [images-video.md](images-video.md#speech-and-voice)); wins over `POST_VOICE` |
| `AI_NGROK` | `ngrok` | the ngrok program that opens the link to the tracks |
| `AI_VIDEO_ASPECT` | style | clip aspect |
| `AI_VIDEO_RESOLUTION` | `720p` | `grok-openrouter` |
| `AI_VIDEO_MAX_REFS` | `8` | references per clip |
| `AI_VIDEO_TIMEOUT` | `600` | seconds of Veo polling |
| `AI_ERA_LOCK` | – | e.g. `1990s`: an era-drift guard line, used when the scene has no `setting` |
| `DRY` | off | `grok-openrouter` writes the prompt and payload instead of submitting |
| `AI_WHISPER_MODEL`, `AI_WHISPER_DEVICE`, `AI_WHISPER_COMPUTE` | `medium`, `cpu`, `int8` | `srt`, `dub`, `dynamic-subtitles`, `check-clips`; `voice-lines` defaults to `small` |

**TTS under `--llm openrouter`** goes through OpenRouter's Speech API (`/audio/speech`) with the Gemini voices of `tts.VOICE_MAP`; an `openai/gpt-audio*` model goes over chat SSE with `tts.OPENROUTER_VOICE_MAP` (`tts.voice_map_for`). Tone is sent as a leading `[tag]`; a non-`.wav` output is transcoded by ffmpeg.

## A/B switches

Off by default; for comparing prompts and sketches.

| Variable | Effect |
|----------|--------|
| `AI_PANEL_PROMPT=lean` | `lean_panel.lean_prompt`: tagged blocks, the panel first (`<task>`, `<panel>`, `<light>`, `<blocking>`, `<rules>`, `<style>`, `<setting>`), each image in a numbered `<attachment>`, with short captions (`render_utils.ref_text`). The style loses the `LEAN_DROP` sections, format lines, evidence quotes, and close-up sections of another scale; a blocked panel also `LEAN_DROP_BLOCKED`, the `CAMERA` / `LENS` lines and any camera or sun wording but the block's |
| `AI_POSITION_FIELDS=1` | Pass 1A fills where each person is as fields (`spot`: anchor, an object there and the metres left to it, a person at the same anchor, distance, detail) and code writes their `position` (`screenwriter/position_fields.py`) |
| `VIDEO_PROMPT=lean` | `grok-openrouter` sends `lean_prompt.lean_video_prompt` (~1.8 KB: SHOT, CAMERA, WHO, MOTION ANCHORS, ACTION, MEANWHILE, speech, SOUND, KEEP, AVOID; each fact once) |
| `VIDEO_PROMPT_SIMPLE=1` | `grok-openrouter` sends the original x.ai prompt (`prompt_builder.simple_video_prompt`) with the first frame alone |
| `VIDEO_EXTRA_TURN_REFS=1`, `0` | up to two neighbouring views of the place go with every clip whose people or camera turn, or walk to a door (`turn_views.panel_video_turn_refs`), judged in the clip's aspect; `0`: with none; unset: with a clip whose camera pans (`blocking.pans`), and `room-views VIEWS=used` renders those views |
| `AI_SKETCH_CROP=close\|all` | open gate for portrait panels, below (default `none`) |
| `AI_MANNEQUIN_LAYER=1` | a third image that places people in the view, below |
| `AI_SKETCH_TEXTURES=gray\|faded` | the blocking sketch painted with the place's view pictures, below (default `none`) |
| `AI_PLATES=1` | an outdoor panel away or turned from its view's camera shows an empty picture made for its camera, rendered by `make plates`; View-Opposite comes with `VIEWS=truth`, and `production` runs `plates` ([places.md](places.md#plates)) |
| `AI_OPENROUTER_LAST_FRAME=1` | ignored with a warning: OpenRouter rejects end frames; only `animation veo` sends one, from `_start` / `_end` panels |

**Open gate** (`blocking_sketch.gated`):

- `close` gates ECU, CU, MCU and MS; `all` every panel whose gate lens fits `SKETCH_HFOV_MAX` (`blocking.gate_fits`: a 9:16 hfov up to 83.6° at 3:4, 53.4° at 4:3).
- A gated panel renders at 3:4 (`blocking.GATE_ASPECT`), a car interior at 4:3 (`CAR_GATE_ASPECT`), with an unmarked sketch of the same camera spanning it and `blocking.gate_line` in the prompt, then is cropped to the centred strip of its own aspect (`gate_crop`). The QA judge and the editor work on the crop.

**Mannequin layer**, for room and outdoor renders:

- IMAGE 1 is the view PNG, IMAGE 2 the blocking sketch, IMAGE 3 the mannequin layer: the panel's mannequins from the view's own camera over a light greyscale copy of IMAGE 1 (`blocking_sketch.on_view`, `LAYER_GROUND_KEEP`). `panels.LAYER_STEPS` follow (place people as IMAGE 3 stands them, then frame as IMAGE 2's camera), then the other refs.
- The mannequins are the view sketch with minus without them, near mannequin colours only (`blocking_sketch.mannequin_layer`).
- Panels whose view shows none of their people, outdoor panels shot over `view_geometry.SAME_SHOT_M` from their view's camera (`prompt_block.view_too_far`), and the QA judge, are unchanged.

**Sketch textures** (`blocking/sketch_textures.py`, `render3d/textures.py`), for room and outdoor panels:

- Each view PNG of the place is projected through its own computed camera onto the anchors' geometry, where that camera sees it, and drawn from the panel's camera under the sketch's lines: `gray` without colour, `faded` with about half. People and staged props keep their sketch colours. What no view shows takes its object's colour; past the geometry, a panorama of the views.
- The painted sketch replaces the plain one in the render, the exports and the sheets, with `texture_note` in the prompt; it is cached beside it as `<sketch>--<mode>-<hash>.png`. The QA judge keeps the plain sketch.
- A view paints nothing when it is flagged `needs_regenerate`, its QA ended `accepted` (never passed), its computed camera is not its saved `.sketch.scene.json`'s, it shows no anchored object, stands inside one, or repeats the picture of a view that looks another way (`textures.usable`); the log names it. A picture that merely disagrees with its anchors is not detected: flag it `needs_regenerate`.
- Cars and panels with `location_variations` keep the plain sketch.
