# Places: views, anchors, sketches, truth chain

A place is several refs, one per camera, all rendered empty. Its geometry is the `anchor_points` of its truth view; sketches, positions and panel cameras are computed from them.

```mermaid
flowchart TD
    card[Reference card] --> vocab[detail-rooms: vocabulary] --> plan[room-plan: checked anchors]
    plan --> sk1[Plan sketch] --> vfe[Truth view: VFE]
    vfe --> vte[VTE] --> derived
    plan --> sk2[View sketches] --> derived[Derived room views]
    sk2 --> vte
    vfe --> derived
    vocab --> prim[Truth view: View-Primary] --> outd[Derived outdoor views]
    prim --> read[Anchors read from the image] --> sk3[View sketches] --> outd
    plan -.->|text-first outdoor anchors| sk3
    sk3 -.-> prim
```

Each view is judged before the next step uses it ([Truth chain](#truth-chain)).

**Contents**: [Views](#views) · [Landmarks](#landmarks) · [Street ground](#street-ground) · [Sun](#sun) · [Terrain](#terrain) · [Raised station](#raised-station) · [Coordinates](#coordinates-and-anchors) · [Truth chain](#truth-chain) · [QA bands](#qa-bands-room-views) · [3D sketch](#3d-sketch) · [Complex](#complex) · [Stairwell](#stairwell) · [One level, one room](#one-level-one-room)

## Views

| Place | Views | Truth |
|-------|-------|-------|
| Room | 10 | `View-From-Entrance` (VFE) |
| Outdoor place | 6, plus zooms on demand | `View-Primary` |
| Rooftop | 9 | `View-Primary` (aerial) |
| Vehicle | `Exterior`, `Interior-From-Entrance`, `Interior-To-Entrance`; a walk-in one (bus, carriage, tram) `Exterior` and a room's ten | – |

### Room

`View-From-Entrance` (VFE), `View-To-Entrance` (VTE), `View-From-Left-Wall`, `View-From-Right-Wall`, `View-Center-To-Far`, `View-Center-To-Entrance`, `View-Center-To-Left`, `View-Center-To-Right`, `View-By-Far-Wall`, `View-By-Entrance` (`views/view_catalog.py`).

- Center and By-* (`view_geometry.CUT_STATIONS`) cut the room at their station, as wall views cut `WALL_INSET_M` in (`view_inset_m`); the reference's lens stands back behind the cut (`_view_rig`), outside the room if it must. A By-* station lies `by_run_m` from its wall (`BY_CUT_M`, `BY_DEPTH_SHARE` of a shallow room).
- The room's own walls given as an object with no footprint (`room_models.is_shell`) are not drawn: the sketch has them.
- An object centred before a station's cut whose far face reaches over `CUT_STRADDLE_M` past it is partial: the sketch keeps it sliced (`room_sketch._cut`, `sliced_ids`) and the anchor block lists it under OBJECTS PARTIALLY VISIBLE, pointing at the sketch. Both sides apply the same rule. A wall view's cut still hides whole what stands against its wall.
- Panel cameras on a station stand at its spot with its in-room lens (`view_choice._panel_rig`): the reference's cut would strike people behind the station.

### Vehicle

`Interior-From-Entrance` looks back from the rear-view mirror; `Interior-To-Entrance` looks at the windshield from behind the rear seat. These are the cameras of the car shots `mirror-back` and `rear-center-forward`.

### Outdoor place

| View | Camera |
|------|--------|
| `View-Primary` | at the anchors' *station* (`anchor_points.station`), looking ahead at the action |
| `View-Opposite` | three quarters along, looking back |
| `View-Ortho-Primary` / `View-Ortho-Opposite` | left / right side edge at mid-depth, in the facade, looking across at the right / left side |
| `View-Primary-Ortho-Wide` / `View-Primary-Opposite-Ortho-Wide` | a long run of the right / left side, from the other side's curb |

- `View-Ortho-Primary` (films the right side from the left edge) and `View-Ortho-Opposite` (films the left side from the right edge) stand at mid-depth, in the facade; the sketch cuts the facade 0.5 m past its street face (`view_geometry.view_camera`, `room_sketch._edge_cut`). A facade whose back stops up to `CLEAR_M` short of the edge still holds the camera; so does one right across the lens on the camera's side of the place, up to `EDGE_FACADE_M` in.
- `View-Primary-Ortho-Wide` (the right side) and `View-Primary-Opposite-Ortho-Wide` (the left side) show a long run of one side: from the other side's curb, `CLEAR_M` off its facades' street face (`WIDE_KERB` in without one), `WIDE_ALONG` in from the end behind the camera, turned `WIDE_YAW_DEG` off square toward the far end, on a 24 mm lens (`WIDE_HFOV`); off the edge, so nothing is cut (`view_geometry.wide_camera`, `view_catalog.WIDE_VIEWS`). Frame-side and direction tables read each as its ortho view (`VIEW_ALIKE`). Their headings are diagonal unit vectors in metres; the anchor block measures depth in metres. Older casts get them from `room-views`. Not on rooftops; `positions` never moves them.
- A non-Primary camera inside any other solid taller than the eye, or within `CLEAR_M` of its face, steps forward until clear; one standing in a pool steps back behind it, to see across it (`view_geometry._out_of_solids`). Facades are `room_models.is_facade`: a facade word that names the thing, not one after a preposition ('table against facade' is a table).
- A raised station's views turn in place on its deck. With the drop on one side and no roof (a ledge, a balcony: `view_geometry.ledge_station`), Opposite stands `LEDGE_OUT_M` out over the drop, level with the floor, so what lines the edge is before the lens; the two Ortho views stand a quarter in, at the floor's middle depth.

**Action box** (`street_rules.action_box_m`): where a place's people act, its zones and the cover within 3 m of them; a rooftop's `roof_box_m` for the ground. `room-plan` computes the station from it (`view_geometry.action_station`): back until the whole box is in the View-Primary lens, written into the card's STATION line.

- A shore counts `_BERTH_M` of its water in (`street_rules.with_berths`): the camera stands at the waterline, half its foreground water, not on the beach. Every sketch draws open water (`is_water`) in the pool's blue.
- A plan whose lens misses a zone is asked again (`unframed_issues`, `street_rules.ACTION_AHEAD`): a place is deeper than its action by the camera's distance.
- An action over `ACTION_MAX_M` (`span_issues`) is logged with the plan's issues, never asked again: only the setup, the bible or the cast can split a place.
- A raised station, a rooftop and anchors read from an image keep theirs.

**Custom stations** (`view_geometry.custom_station`): a view with an `anchor_points.custom_stations[suffix]` entry stands there. The entry is `[x, y, fdx, fdy]`, x and y within `STATION_SPAN`, the heading normalised; anything else is warned and ignored. An outdoor view not yet rendered whose default camera frames no anchor, or has a solid within `WALLED_M` filling most of its lens (`view_geometry.walled`), is moved by `render_sketches` from its station to the spot with the most open view that frames two landmarks, else one, the nearest of those (`view_geometry.landmark_station`, saved with `auto_stations`): with no sketch a bank comes out mirrored and its judge cannot tell. A station set by hand and a rendered view stay; a view left with no sketch is listed for a person to look at (`view_judging.unsketched_views`: the end of `room-views`, `look_at` in its summary, `check-screenplay`).

- `positions` sets one for Opposite and the two Ortho views not yet rendered (no PNG, or `needs_regenerate`), never for View-Primary, a rooftop or a raised station (`view_geometry.active_station`, `positions.active_stations`).
- It keeps the default heading, centred on where the place's panels show people (in-frame `pos`, else the placement anchor's middle, with the cover beside them, plus `ACTIVE_MARGIN_M`), as near as that fits the view's lens, at least `STATION_NEAR_M` off, never farther than the default, out of solids.
- It applies in memory for the cameras and is saved only with `--write`. The views it wrote are listed in `auto_stations`, and only those are replaced: a station set by hand is kept.

**Zoom views** (`<Parent>-Zoom-2x`; `view_catalog.ZOOM_VIEWS`, `view_geometry.zoom_hfov`, `room_views.create_zoom_view`) exist for any of the 6 non-rooftop outdoor views, on demand only:

```bash
make zoom-view PLACE=<Place> VIEWS=<View|all>    # CROP_ONLY=1: a 2x centre crop, no image-model call
```

- `casting` and `remake_room_refs` never create them. `CROP_ONLY=1` suits seating in a large arena.
- Same camera position and heading as the parent view, half `tan(hfov/2)`: 28 mm `65°` → `35.3°`, 40 mm `48°` → `25.1°`, 24 mm `74°` → `41.3°`.
- `room-views` renders and QAs existing ones after their parent views, with a 2× centre crop of the parent PNG (and the zoomed 3D sketch when anchored) as the reference and truth image.
- Render, QA and edit take an existing zoom in place of its parent, under the parent's name, when its frame holds all the panel's camera sees at the place's edge and beyond (`view_geometry.zoom_holds`, `ref_resolver._zoomed`); a location variation keeps the parent.
- Frame-side and direction tables read each via `VIEW_ALIKE`; `_counterpart_slugs` / `usable_views` include them only once their JSON exists.

### Plates

A plate is an outdoor place's empty picture for a panel's camera, pulled back to hold the action (`refs/plates.py`, `artist/plate_render.py`). `make plates` renders them, after `positions WRITE=1`; `AI_PLATES=1` shows them.

```bash
make plates SCENE=2 DRY_RUN=1    # lists the plates and the most images they can cost
make plates SCENE=2              # then AI_PLATES=1 make panel-by-panel-with-qa SCENE=2
```

- A panel needs one when its view shows another picture: shot from over `plate_render._VIEW_FAR_M` away, or turned over `_VIEW_TURN_DEG` and not holding the panel's whole frame; never an MCU, CU or ECU, a screen, a lens too wide for 16:9 (`gate_fits`), nor a panel with `location_variations`. One whose saved camera is over `_MOVED_M` off is skipped with a warning to run `positions --write`. Cameras within `NEAR_M`, `NEAR_DEG` and `LENS_RATIO` share one.
- Its camera (`plate_camera`) keeps the panel's heading and goes back and up to 2 m up, `PULL_M` in all, tilts down and widens until the most of `action_points` and of the panel's own frame is in it: people's spots, boats' berths, what the motion names. It enters no solid and stops before one that would fill a side of the frame. What the panel's sketch strikes is struck here too, and what stands behind the panel's camera (`sketch_specs.plate_spec`).
- The guide, image 1, is that camera's sketch without people and boats (`textures.Pictures.plain`): each object in the one tone its views' pictures give it, shaded, a line where the next begins; open water in `_WATER_TONE`, a natural slope one ramp, an open arch dark inside. No photograph is projected on it: scraps land beside the rough blocks and are drawn as things. View-Primary and View-Opposite follow, no other plate: an edit copies its framing. View-Primary must be rendered, not stale and not merely `accepted`; with `AI_PLATES=1` View-Opposite is rendered with the truth views (`view_refs.scoped_views`).
- Each picture takes the saturation of View-Primary's warm tones before it is judged (`plate_tone.toned`).
- The request (`plate_prompt`) is tagged text, the images bare and in its order: the Image API parts text from images. Each `<image>` has a role, its use, what to ignore in it and which landmark is where on it (`textures.layout_of`); each `<landmark>` is told once, with its place in this frame and the view that shows its true look. `landmarks` cuts an entry's distances and door, and from ground, water and walls the clauses about other landmarks: told twice, a cave is drawn twice. An edit sends the picture first, with the same text. The judge reads the same `<landmarks>` and names images by role.
- The judge (`room_critic.analyze_plate`) answers three questions: is it the same place, does it hold the action, what to edit to match. It passes from `PLATE_PASS`, or from `ROOM_QA_INSTRUCTION_UNTIL` with only low-severity issues or nothing to act on, an opening up to `PLATE_OPENING_OFF` of the frame off, and never with dry ground where a boat is to float (`apply_berths`) or with another shape or height of what the action stands at (`plate_render._stage`, `apply_stage`), nor with a horizon over `HORIZON_OFF` off the camera's or landmarks at another size than the sketch's (`apply_camera`). A failed picture is edited by the third answer, beside the place's pictures but never the sketch, at most `MAX_EDITS` times, always from the best one so far, which is kept. Only `passed` plates are shown; a `failed` one is not rendered again without `FORCE=1`, a `blocked` one (saved, not judged yet) is judged without a new render, then edited like any other. To take a failed one by eye, set its `status` to `passed`.
- Render, QA and edit get the plate under the view's name with its own description (`ref_resolver._plated`); the mannequin layer and `view_apart_line` take its camera; it paints the place's other sketches. Scene grids and video refs keep the view; `sheets-sketch-background-render` shows the background the render gets, so run it with the same `AI_PLATES`.
- The viewer shows each panel's plate with its verdict, a failed one too, from `cinematic_render/plates.json` (`plates.write_index`, rewritten by every `make plates` but a `DRY_RUN`), and all of `outdoors/`, stale ones included, as type `Plate` in Casting.
- Files: `ref_thriller/outdoors/<place>-x-y-z-h<heading>-p<pitch>-f<lens>.{png,json}`, beside them the plain and the painted sketch. The name is the panel's camera, `view` in the card the plate's own. Changed anchors, a changed View-Primary picture or a raised `PLATE_VERSION` make a plate stale (`plates.source_key`).

### Rooftop

An Outdoor place whose name says roof (`utils.rooftop`). Its 9 views are laid out on `raised_stations.roof_box_m`, not on the place's box (which spans the street). The roof box is the decks under the station plus the building's own roof surfaces within 0.5 m of them (never one named adjacent or neighbouring).

- `View-Primary`: high oblique aerial from behind the rear edge, as high as it stands back (1.5 × the roof's longer side, ≥ 10 m). Rendered from the anchors' sketch when they exist; judged as an aerial (`room_critic.analyze_outdoor_description(rooftop=True)`).
- Per edge (Front = +y, Rear, Left, Right): `View-<Edge>-Edge-Out` (2.5 m in, 3 m up, pitched 25° down past the parapet) and `View-<Edge>-Edge-In` (4 m out, 5 m up, aimed at the deck's middle). See `view_catalog.ROOFTOP_EDGE_VIEWS`, `view_geometry.rooftop_rig`. Frame-side and direction tables read an edge view as the street view of its heading (`ROOFTOP_ALIKE`, in `VIEW_ALIKE`).
- Panels use only the edge views. A panel on the aerial or a station view starts from the edge view seeing the most faces (`view_choice._end_view`), then turns as any panel does.
- A panel camera 1.6 m or more from its location view's camera (rooms and streets too) gets a block line: take materials, light and objects from the reference, never its framing, lens or scale (`prompt_block.view_apart_line`).
- **Stated distances** (`street_rules.distance_issues`): a thing the vocabulary puts N m away (up to `OUTDOOR_MAX_M`) needs a `room_m` whose longer side is at least 0.8 N.

## Landmarks

An outdoor place is told apart by its landmarks (`street_rules.LANDMARKS`): a landmark is an object at least `LANDMARK_HEIGHT_M` (2 m) tall, marking at most `LANDMARK_GAP_M` (15 m) of depth, and not something every stretch has (a door, a window, a curb).

- Casting writes the rule into the View-Primary slot; the View-Primary render gets it (not an aerial, not a place without ground); the View-Primary QA (`room_critic.analyze_outdoor_description`, not a rooftop) treats a side without them, marks too alike to tell, or mirrored sides as a high-severity architecture issue. It gets the render's own frame (`anchor_prompt._anchor_visibility_block`, `frame_block`, from `view_judging.evaluate_view`): what lies outside the frustum or behind the lens is never asked for, and a side's landmarks count only in frame. Derived views never get it: they copy the truth view.
- The anchor reading (`room_anchors.run_room_anchors`) asks for a height on every object, one object per building, and zones named after the landmark they lie by. `street_rules.landmark_issues` checks the result: a built side with a stretch over 15 m unmarked, a tall object running further (split it), more than half the landmarks twinned across the street, a missing height, a zone over `LANDMARK_REACH_M` (6 m) from every landmark or not named after the nearest. A failing reading is retried once with its issues; what is left is saved as `landmark_issues` on the JSON and logged: the image lacks them, re-render View-Primary.
- Blocking names the nearest landmark within 15 m after the anchor, outdoors only (`place_lines.landmark_clause`): in the block's actor and prop lines and in `visual_disposition` ("at [zone], 3 m from [tram-pole]").
- Places that already have a screenplay keep their anchors; the check only reports on them.
- A side mostly water needs no landmarks (`street_rules._over_water`).
- `street_rules.station_issues` fails an outdoor plan whose View-Primary station has something over 1 m tall within `STATION_AHEAD_M` straight ahead.

## Street ground

A street's ground is strips running its whole length, never one room-wide entry (`street_rules.STREET_GROUND`): the `roadway` (side `middle`), a `<side>-sidewalk` and a `<side>-curb` for each built or represented side. Each is an object entry with `width_m` and `height_m`.

- An unpaved street (`street_rules._UNPAVED_RE`: its roadway says "unpaved" or "dirt road") has no curb, and a sidewalk only where a boardwalk or footpath is listed.
- The street vocabulary prompt asks for them; `street_rules.street_ground_issues` sends back a missing roadway, a missing sidewalk or curb on a built or represented side, an unsized strip (missing `width_m` or `height_m`) or a room-wide entry that names the ground. A non-street venue (arena, park) has none to mark.
- A roadway and its variants (road, carriageway, asphalt, tarmac, cobblestone, cobbled, macadam) classify as `patch`; sidewalks and curbs keep their own categories. Both are walkable surfaces, never obstacles in the plan (`floor_walk.NOT_OBSTACLES`); people placed `at`/`on` a sidewalk, curb or ground patch stand on it (`spots._SURFACES`).
- The outdoor anchor reading (`room_anchors._street_positions`) lays the strips edge to edge across x, each spanning the full street length (`y = 0.5`, `depth_y = 1.0`): left facades, left sidewalk, left curb, roadway centred at `x = 0.5`, right curb, right sidewalk, right facades. Each strip's `width_x = width_m / room_m width` with `x` at its centre, `z` on the ground and `height_m` as given; `room_m` width is the strips' `width_m` added up.
- **Crossroad**: a street someone turns out of at a corner ends in a `crossroad` entry at its far end (`street_rules.CROSSROAD`: casting's View-Primary slot, the street vocabulary; `CROSSROAD_ENTRY`: its fields): facades, sidewalks and curbs stop at it, so the picture has an opening on both sides. In a `route` scene `street_links.arms` lays the two streets in one frame of metres, the next one turned by the walker's `turn`: the panel sketch draws the other street's facades past the crossroad, and the block names those no facade of this street hides (`place_lines.arm_lines`). Without a `crossroad` anchor in the street turned out of, neither shows the other.

## Sun

One sun per Outdoor place: `anchor_points.sun` (`azimuth_deg` in `facing_degrees_y` terms, `elevation_deg`); default behind View-Primary over its left shoulder at 40°. Every view's render and QA text and every outdoor panel's blocking gets a `SUN:` line for its own camera (`blocking.sun_line`), overriding camera-relative sun wording.

The light text adjusts it: View-Primary's description for views, `lighting_master` + `lights_and_camera` for panels. A panel's location variation wins over that text: its weather unless `clear`, its time unless the text is overcast (`place_lines._light`).

| Light text | Sun |
|------------|-----|
| overcast, rain, fog, falling snow | none |
| night or moonlight, unless a time of day is named | none |
| dawn, sunset, golden hour | 15° |
| noon | 65° |

## Terrain

- Outdoor view cards carry `ground` (`false` for open sky, space or water) and `medium` (`air` | `water` | `vacuum`); missing = ground under air (`ledger.terrain`). Casting writes one value per place (`bible_casting.terrain_of`) and backfills older cards without a rewrite (`_backfill_terrain`).
- No ground: no anchors, sketches or blocking (`room_qa.places_without_anchors`); station views render from View-Primary alone as a backdrop plate.
- Water: no sun line. Vacuum: the sun stays, shadows pitch black.
- `annotate` writes a panel's `terrain` when it is not ground under air, or its `state.gravity` is not `normal` (`gravity` then in it; water and vacuum keep their own physics); `prompts.place_physics` turns it into a motion line and a sound line for render and video prompts; Pass 3 gets both per place (`passes.terrain_block`).

## Raised station

A station above the ground around it (rooftop, balcony, bridge deck, cliff edge, a ledge up a canyon wall). The station stands where the people act (`street_rules.STATION_LEVEL`); `ledge_issues` fails a plan whose zones are on rocks or a floor over `LEDGE_M` up with the station below: nothing holds them there.

- `anchor_points.station_level_m` (clamped to 300; `raised_stations.level_check` logs one above the described storeys + 1, × 3 m) and a `level` (`station` | `ground`) per object and zone. z = 0 is the station floor; a ground object's z and `height_m` are from the ground. The anchor block gives heights there as the sketch draws them, from the station floor (`anchor_prompt._anchor_visibility_block`).
- Always read anchors through `room_geometry.rebased`. It fills a missing `level` (station when the footprint overlaps the station's decks), and rebases anchors that put z = 0 on the street with the station's deck over 1 m up.
- The sketch lays the ground at −level with a building mass under the decks. People at a ground anchor stand at −level; solids block only their own level; a ground object in the background reads "below, N m down".
- Whoever is `at` or `behind` a rock or rail at the raised floor's edge stands on the floor, not over the drop (`raised_stations.station_floor_m`). A gaze at an anchor the place does not have, or at a bare name that is nobody and no prop of the panel (the other place of a crosscut), goes out over the drop (`over_the_drop`): the side the floor leaves open, or, when it fills the place, the way View-Primary looks from a station near its back.
- A `motion_action` to the other level is a camera conflict unless it falls (no stairs between levels are modelled).
- A roof, balcony, terrace, bridge, cliff or ledge place without the field logs `re-run room-plan ROOMS=<place> FORCE=1`.

## Coordinates and anchors

- x runs image-left → image-right as seen from the entrance; y runs entrance → far wall. "Left wall" is the left wall in VFE.
- `anchor_points` on the VFE (outdoor: `View-Primary`) JSON: positioned, sized doors, windows, furniture and standing zones. Sketches, positions and panel cameras are computed from them. Ids come from `room_vocabulary` (`detail-rooms`).
- The screenplay is placed on anchor ids: never regenerate anchors of a place that already has a screenplay; make the rest fit them.
- `width_x` and `depth_y` are fractions of `room_m`. Footprints read in metres (any above 1) are rescaled to fractions (`room_geometry.fractional`): when the anchors are read, and in `rebased` for anchors already saved. If most sized objects are metric, every object is rescaled; otherwise only those above 1.

## Truth chain

- Room: VFE is truth; VTE renders from VFE, plus its own sketch when the room has a floor plan; every other view from VFE + VTE + a 3D sketch. Outdoor: `View-Primary` is the only truth.
- A view is truth after it passed QA, or was accepted high enough to be usable ([QA bands](#qa-bands-room-views)).
- A new VFE image invalidates VTE and the derived views and drops VFE anchors, except anchors from the floor plan and an anchored rooftop's aerial (`room_qa._vfe_changed`). A new VTE invalidates the derived views. A sketch change stales VTE only when the room has a floor plan; a changed plan sketch stales VFE.
- A passed view is skipped while its PNG hash matches `qa.png_sha256`.
- `needs_regenerate` on a ref JSON marks its PNG stale; `refs` and `room-views` re-render it.

## QA bands (room views)

The minimum of the style, architecture and geometry scores decides (`room_critic.decide_room_view_action`):

| Score | Action |
|-------|--------|
| `< 5` | re-render from scratch |
| `5–7` | re-render with corrections; a targeted edit when 1–3 local edits cover it and no style or geometry issue is high |
| `8` | targeted edit |
| `≥ 9` | accept |

- `≥ 7` with only low-severity issues, or with nothing to act on (no issue, edit or re-render asked), is accepted too (`room_critic.normalize_room_view_qa`).
- After failed targeted edits, a `≥ 7` view with no high-severity issue keeps its image rather than re-rendering (`view_qa_loop.run_view_qa_loop`).
- A candidate replaces the live PNG only when it ranks better (accepted, then score, then fewer high and medium issues: `view_qa_loop._qa_rank`); the live PNG is judged once.
- A view out of attempts is `accepted` (`qa.warnings: [stop_after_max_attempts]`, best image kept) and not judged again while its PNG is unchanged; `FORCE=1` re-renders. Old `failed` records are settled the same way (`view_qa_loop._settled`).
- An accepted truth view is not truth. By default an accepted truth view with overall >= `ROOM_QA_FULL_REGEN_BELOW` is treated as usable (`unverified_truth`, warning logged) and does not block the chain; `--strict-truth` blocks any accepted (not passed) truth view. `--allow-unverified-vfe` / `--allow-unverified-vte` continue past a non-usable truth view. An API error marks a view `blocked`.
- **Climbs** (`anchor_prompt.climbs`): which way each stair, ramp or stepped `custom_shape` goes up in the view is stated in its line of the anchor block. The judge reads it from the image on its own (`climbs_seen`); the opposite way is a mirrored image and fails the geometry (`room_critic.apply_climbs`).
- **Openings** (`room_sketch.openings`): the judge reads where an outdoor view's `MAX_OPENINGS` largest objects with `opens` (a cave mouth, a gate) are in the image (`openings_seen`); a centre over `OPENING_OFF` of the frame from the plan's fails the geometry (`room_critic.apply_openings`).
- Views along an `axial` room get `view_judging.LONG_SPACE_RULE` (past mid-depth, wall fixtures judged by side, order, presence).

## 3D sketch

A flat-colour render of the anchors from the view's camera (PyVista). It fixes camera, perspective and placement; materials come from truth images. Where it exists (VFE and VTE from the plan, a planned View-Primary, an anchored rooftop's aerial, derived views, panels) it is image 1 in the render prompt (image 2 for a zoom view) and geometry-only truth in QA (View-Primary is judged without it). Without a floor plan VTE renders from VFE alone. `AI_SKETCH_TEXTURES` paints a panel's sketch with the view pictures ([environment.md](environment.md#ab-switches)).

### Camera (`view_geometry._view_rig`)

- A wall view (VFE, VTE, side walls) stands behind its removed wall, level at mid-wall height (`room_geometry.room_eye_m`), far enough back that at the `WALL_INSET_M` cut the frame just fills the room's cross-section: floor, side walls and ceiling enter at the cut, nothing past them. `ROOM_LENS_HFOV` (75°), widened up to 90° when the setback hits `MAX_SETBACK_M`.
- The entrance wall's doorway is cut at its door anchor; a closed leaf keeps the wall whole (`shapes._build_room`).
- A floor anchor whose stated foot is within `_RESTING_TOL_M` of a floor piece's stated top under it stands on that top (`room_sketch._resting_top_m`).
- The lens clears its space: an object around the lens or across the first 0.5 m toward the subject (stopping 0.15 m short) is struck from sketch, section cut and frame inventory (`lens_lines.blocks_lens`), in a panel sketch everything up to the people it frames but a door, window, vehicle, boat, two-wheeler or platform, struck only in those 0.5 m; a `custom_shape` is met by its parts (`custom_shapes.custom_parts`), and a hollow one round the target (a booth) is struck whole when an opaque part crosses the line to it (`lens_lines.walls_in`).

### Furniture (`render3d/furniture.py`, `room_models.py`)

- Office, executive, swivel, desk, computer, gaming, task or operator chair or armchair (`room_models.is_swivel`): chair on a five-star base. A sofa under 1 m is one seat.
- **Long seats** (`room_sketch.long_seat_facing`): a bed, sofa or bench turns by its facing (`FACING_ALIGNED`), snapped to its footprint: a bed's foot along its length, a sofa's front across it.
- **Bed facing** (`PLAN_RULES`, `plan_wording._stated_head`): a bed's, gurney's or stretcher's facing points to its foot; notes putting its head end at a wall must agree.
- **Bedside tables** (`plan_issues._bedside_issues`): stand within `BEDSIDE_GAP_M` of the nearest bed, beside its head half; else the plan is retried.
- **Fronts** (`plan_issues._front_issues`, `furnishing_rules.FUNCTIONAL_LAYOUT`): `FRONT_CLEAR_M` before a screen, cabinet or shelf against a wall (its front is the side away from that wall) holds nothing taller than `LOW_M` or the face's lower edge; seats, a worktop before storage, the support and an object the vocabulary puts `in front of` it are exempt. The vocabulary, its critique and `PLAN_RULES` state the same rule.
- **Open centre** (`furnishing_rules.OPEN_CENTER`, `plan_issues._center_issues`): nothing both taller than `WAIST_M` (1.1 m) and wider than `WIDE_M` (0.8 m) stands off the walls in the middle half of a room. Seats, benches, tables, counters, columns, stairs, platforms, fences, railings, partitions and cabins may; so may shelving in a shop, library or store, and a non-storage piece its description puts in the centre (`built_round`). A hall of a named kind (`hall_scale`) is not checked. `center_issues` sends a vocabulary that puts storage there back to its critique.
- **Service counters** (`plan_issues._service_issues`, `furnishing_rules.SERVICE_COUNTER`): a bar, shop, checkout or reception counter (by its id, label or vocabulary; a kitchen worktop is not) keeps `STAFF_AISLE_M` of floor between its long side nearer a wall and that wall or what stands before it; one with a zone behind it is left to the zone's aisle check. The vocabulary, its critique and `PLAN_RULES` ask for `SERVICE_AISLE_M`.
- **Cabins** (`furnishing_rules.CABIN` in the vocabulary, its critique and `PLAN_RULES`; `room_models.is_cabin`): a booth, cubicle, kiosk or lift car people stand in (its head noun: a `phone-booth-door` is a door).
  - It is a generic object drawn by its `custom_shape`, glass in tone `glass`. Its footprint is stood in, not an obstacle to zones and paths.
  - A door or zone within `CABIN_FACE_M` of its footprint is in its own walls: no partition across the room, no wall check (`furnishing_rules.cabin_at`). The door is drawn as a glass pane in its frame when the cabin's shape has glass, as is any door whose id or label names glass (`furnishing_rules.glazed`).
  - The plan fails a cabin without operations, under `CABIN_INSIDE_M` deep, or with its door or zone off it (`plan_issues._cabin_issues`).

### Walls, doors and outdoors

- A plain block over `COVER_SHARE` of an outdoor place (`room_models.is_cover`) is not drawn: everyone there would stand inside it. `street_rules.cover_issues` fails the plan for it, and for a tree that wide.
- A door, archway or portal off every wall indoors is an interior doorway inside a built partition; an opening with no `opens` has no leaf (`room_models.partition_pieces`, `door_opens`).
- Glazed walls are windows; glass is translucent (`shapes.GLASS_OPACITY`) and hides no line.
- Parapet / breastwork: solid low wall under a coping. Pitched, gabled, sloping or hipped roof: a gable. Balustrade: balusters, only when railed.
- Outdoors: a tree is drawn by the kind its id or label names: a palm's ball on its trunk (its anchor is the trunk), a conifer's tiers, else a broadleaf's lobes from `outdoor.CROWN_FROM` of its height up, never a ball on a bare pole; the trunk at most `outdoor.TRUNK_MAX_R_M`; a parasol is a pole and canopy; a pool is coping round water at ground level whatever height its anchor states; a flower bed is a low hedge; a facade, building or pavilion is the generic block whatever it houses. Text after `beyond` is a place, not the head noun ('palm-beyond-wall' is a palm).

### Raked seating

`prompts.RAKED_SEATING` states the rule in casting, the vocabulary and `PLAN_RULES`; `furniture._tiered_seats` draws it. Seats in rows are one object per block, facing what they watch, row 1 at the front.

- **Fields** (`room_models.tiers`): `tiers` and `tier_rise_m`. Unstated, the rise is its kind's (`room_models._KIND_RISES`): cinema `CINEMA_RISE_M`, theatre `THEATRE_RISE_M`, lecture theatre or "raked" `RAKE_RISE_M`; flat pews 0.
- **Drawing**: a riser, a bench and a back per row, ignoring the block's `custom_shape`. An object with `tiers` is a chair block one seat high whatever its category (`raked_floor.seats_in_rows`, in `rebased`). A landing, pedestal or flight over the rake no higher than its top row is neither drawn nor stood on (`stepped_by_rake`).
- **In the plan** the rake is floor, never an obstacle. The plan takes the rows its vocabulary description counts (`plan_wording.rows_described`) and fails on:
  - a named seat in a block's aisle (`plan_issues._aisle_seats`);
  - anything else standing in the rows under the top row (`stand_issues._stand_issues`). Free are a ring's arena floor and the strip behind its top row; an awning, canopy or roof over the rows; a mast or box reaching the top row at the back; a wall within `STAND_EDGE_M` of the front;
  - other rows than its description counts (`_fewer_rows`, outdoor stands too);
  - a row rising over `prompts.ROW_RISE_MAX_M` (`_steep_rows`, `custom_shape` steps included) or shallower than `ROW_TREAD_MIN_M` (`_shallow_rows`).
- **On the rake**: a door planned off the ground stands exactly on the rake floor (`room_geometry.raked_up`), one on the ground is a gate under the stands; what stands beside the rows stands on their steps (`room_sketch._rows_floor_m`).
- **Show floor**: its marks (centre, toward each stand, the performers' gate) are vocabulary zones. A zone on a show floor (a patch named arena, sand, ring, pitch, stage, or a ring's opening) needs no landmark beside it (`street_rules.landmark_issues`).
- **Outdoor stands** are seating blocks too, never facades (`STREET_FRONTAGE`; `RAKED_SEATING` in the street vocabulary and the outdoor anchor prompt). Their plan:
  - takes from the vocabulary what the anchors drop: each block's rows, stated rise and opening (`inner_x 40 m`; `plan_wording.rows_described`, `_SEAT_ROWS`, `_RISE_SAID`) and each object's height, its entry's `height_m` or the one its description states (`heights_described`, `_HEIGHT_SAID`);
  - reads a z given in metres as a share of `room_height_m` and drops a room-wide entry planned as one object over the place (`plan_wording.described`);
  - gets the same checks (`stand_issues.stand_checks`), plus a block its vocabulary describes in rows planned with none (`_solid_stands`).
- **High wire**: one planned corner to corner or under `WIRE_LOW_M` fails (`_wire_issues`); the height its vocabulary states ("14 m above") is taken (`_ABOVE`). It is never a deck a station stands on (`raised_stations._deck`).

### Rings

Stands all around an arena, circus ring or pitch are one block with `tiers`, `facing_degrees_y` −1 and an opening `inner_x` × `inner_y`, shares of the block (`RAKED_SEATING`'s arena sentence; `room_models.is_ring`, `is_oval`).

- **Opening**: one given in metres (`inner_x` 40) is read as its share. Without one, `raked_floor.ringed` (in `rebased`) takes the largest patch, else fence, centred inside; else it opens the block by its rows' depth (`RING_TREAD_M` a row each side, leaving at least `RING_OPENING_MIN_M`); else it warns and keeps one flat block.
- **Shape**: `ring_shape` rect or oval (else oval when its words say round, circus, amphitheatre); `aisles_deg` cut `RING_AISLE_M` gangways.
- **Drawing**: per row a riser and a bench, four sides or `RING_SEGMENTS` pieces (`furniture.ring_boxes`). The lens meets those pieces, so a lens over the arena strikes nothing.
- **In the plan**: a ring is walked through and holds what stands on its arena floor; a seat in any block in rows is held, not a clash; a fence is its walls (`_parted`); the entrance sill is reached by the rows' top landing. A non-tiered walkable platform over `HALL_DECK_SHARE` of the floor and `HALL_DECK_M` up fails (`stand_issues._slab_stands`).

### Halls

- **Hall scale** (`prompts.HALL_SCALE`, `HALL_SCALES`): the first clause of the room-wide description names the kind in whole words (`furnishing_rules.hall_scale`: a cinematic shot is no cinema). A hall lower or smaller than its kind's least height and floor goes back to the vocabulary critique with the numbers, and fails the plan (`scale_issues`). A lecture theatre is sized by its rows, a warehouse checked for height only.
- **Raked hall** (`raked_floor.rake_floor_m`, `room_sketch._rakes`, `furniture._rake`): the rows' steps span the room's width (aisles step with them), and a landing at the top row's floor runs behind it to the wall, when that wall is no farther than `RAKE_LANDING_MAX_M` (4 m) or the rows' own depth (`has_landing`; a stand in an open arena has none, drawn or stood on).
- **Height over a rake**: the room is at least `RAKE_HEADROOM_M` over the top row (`resolve_room_height_m`). A hall raised past its stated `room_height_m` keeps its anchors' planned metres, wall objects standing on the rake floor under them, doors exactly on it (`room_geometry.raked_up`, in `rebased`).
- **Entrance at the top**: a rake rising toward the entrance raises the entrance floor (`entrance_floor_m`); VFE's lens stands at the landing's rail (`rake_rail_m`), the cut just ahead of it.
- **Aim**: a view across a rake aims at `_AIM_HEAD_M` over the floor at its far end (`room_sketch.across_rake`): down at the stage, up at the last row. Every other view and panel camera stands on the rake floor under it (`raked_floor_m`).

## Complex

A building, apartment, office, ship, station or estate several places belong to, or a canyon, shore or field whose stretches parties hold apart: `bible['complexes']` (`{key: {name, kind, members, vehicle, design, anchor, seen_from}}`; `seen_from`: Outdoor places that only show it and get its design text too).

- `design` (era, materials, palette, fixtures, signage, wear; `bible_query.shared_design`) is read by casting, `detail-rooms`, renders and QA (`view_refs.with_design`; never baked into `visual_desc`).
- **Style anchor**: the Room member with the most references, else such an Outdoor member. Other members of its type render and are judged with its truth image (passed, or accepted at 5 or more) as look-only (`view_refs.style_anchor_png`); a clear departure caps `style_score` at 7.
- `custom_prompts/config.json` `complexes` (`{name: [member, …]}` or `{name: {members, anchor}}`) wins over the model.
- A complex never enters `bible_hash`: regrouping relinks cards, never rewrites them.

## Stairwell

- One storey of a dog-leg stairwell is the `stairwell` template (`vehicle_templates/build.py`, `kind` building): floor landing with the storey door and two flat doors, a lower flight to a half landing under the window, an upper flight to the ceiling opening where the next storey begins; `room_height_m` is `STOREY_M`.
- Every storey is the same module: a descent from the roof to the basement walks it storey by storey (upper flight down, half landing, lower flight down, floor landing), the roof's stair door and the basement door being the ends. The storey a shot is on is not geometry: it is the panel's `state.storey` (`prompts.STOREYS`, `docs/screenplay.md`), on `storey-sign`.

## One level, one room

- One walkable level is one room: an attic, loft, mezzanine, gallery or theatre balcony is its own place of the complex (bible rule 5), the stairs part of the lower room.
- `view_rules.LEVEL_OPENING` reaches detail, render, QA and casting prompts through `view_rule`: stairs up end at an opening, the floor beyond is not drawn.
- `stand_issues._level_issues` rejects a flat walkable floor above `structure.HEADROOM_M` in a new plan; a step, stage, podium or half landing below it stays. Rooms planned before the rule keep their anchors (and decks on posts) until re-planned.
