"""Judges room and outdoor views against their truth views and descriptions."""
import logging
import math
import statistics
from typing import Any

from PIL import Image

from lib.core.schemas import ROOM_VIEW_QA_SCHEMA
from lib.llm.base import BaseLLM
from lib.studio.geometry.rooms.street_rules import LANDMARK_GAP_M, LANDMARK_HEIGHT_M
from lib.studio.geometry.rooms.room_geometry import WALL_INSET_M
from lib.studio.geometry.rooms.view_rules import view_rule
from lib.studio.geometry.rooms.room_height import resolve_room_height_m
from lib.studio.geometry.views.anchor_prompt import CLIMB_WAYS, _anchor_visibility_block, climbs
from lib.studio.geometry.views.view_catalog import ROOFTOP_EDGE_VIEWS, WIDE_VIEWS, ZOOM_VIEWS, _TURN

logger = logging.getLogger(__name__)

# Maps each QA-eligible view suffix → list of truth source view suffixes.
# View-To-Entrance is checked against From-Entrance only (it's the second primary view).
# All other derived views are checked against both primary views for full consistency.
_VIEW_TRUTH_SOURCES: dict[str, list[str]] = {
    'View-To-Entrance':        ['View-From-Entrance'],
    'View-From-Left-Wall':     ['View-From-Entrance', 'View-To-Entrance'],
    'View-From-Right-Wall':    ['View-From-Entrance', 'View-To-Entrance'],
    'View-Center-To-Far':      ['View-From-Entrance', 'View-To-Entrance'],
    'View-Center-To-Entrance': ['View-From-Entrance', 'View-To-Entrance'],
    'View-Center-To-Left':     ['View-From-Entrance', 'View-To-Entrance'],
    'View-Center-To-Right':    ['View-From-Entrance', 'View-To-Entrance'],
    'View-By-Far-Wall':        ['View-From-Entrance', 'View-To-Entrance'],
    'View-By-Entrance':        ['View-From-Entrance', 'View-To-Entrance'],
}

_DERIVED_VIEW_SUFFIXES = tuple(_VIEW_TRUTH_SOURCES)

# Outdoor views: View-Primary at the station, the only truth image; the others look across the place's middle.
OUTDOOR_TRUTH = 'View-Primary'
_OUTDOOR_TRUTH_SOURCES: dict[str, list[str]] = {
    **{s: [OUTDOOR_TRUTH] for s in ('View-Opposite', 'View-Ortho-Primary', 'View-Ortho-Opposite', *WIDE_VIEWS,
                                    *ROOFTOP_EDGE_VIEWS)},
    **{z: [p] for z, p in ZOOM_VIEWS.items()},
}

# Spatial re-mapping rules per view — injected into the QA prompt so the LLM
# knows what "correct geometry" looks like for each camera position.
_VIEW_SPATIAL_RULES: dict[str, str] = {
    'View-To-Entrance': (
        "Camera at the far end of the room, looking BACK toward the entrance wall and door. "
        "CRITICAL 180-degree turn from View-From-Entrance: left/right are SWAPPED. "
        "Every object that was on the IMAGE-LEFT in View-From-Entrance must appear on the IMAGE-RIGHT here. "
        "Every object on the IMAGE-RIGHT in View-From-Entrance must appear on the IMAGE-LEFT here. "
        "Entrance wall with its door must be visible as the background. "
        "The far wall is directly behind the camera and must NOT be visible. "
        "Furniture count and type must match View-From-Entrance exactly — no pieces added or removed."
    ),
    'View-From-Left-Wall': (
        "Camera on the image-left wall (x=0), looking toward the image-right wall (x=1). "
        "Strict 1-point rectilinear perspective: the image-right wall must be flat and perpendicular to the lens (if the camera stands in a corner looking diagonally at two walls, geometry_score <= 5). "
        "Entrance-side objects (low Y) appear on image-right; far-side objects (high Y) appear on image-left. "
        "Directional rug patterns, floor stripes and ceiling beams/lamps must rotate 90° relative to View-From-Entrance. "
        "The entrance wall and the image-left wall are BOTH behind/beside the camera — neither should be visible as a far background."
    ),
    'View-From-Right-Wall': (
        "Camera on the image-right wall (x=1), looking toward the image-left wall (x=0). "
        "Strict 1-point rectilinear perspective: the image-left wall must be flat and perpendicular to the lens (if the camera stands in a corner looking diagonally at two walls, geometry_score <= 5). "
        "Entrance-side objects (low Y) appear on image-left; far-side objects (high Y) appear on image-right. "
        "Directional rug patterns, floor stripes and ceiling beams/lamps must rotate 90° relative to View-From-Entrance. "
        "The entrance wall and the image-right wall are BOTH behind/beside the camera — neither should be visible as a far background."
    ),
    'View-Center-To-Far': (
        "Camera at center of room, looking toward the far wall (high Y). "
        "Left/right orientation same as View-From-Entrance (image-left wall stays image-left). "
        "Far wall fills the mid-background — it should look closer than in View-From-Entrance. "
        "Entrance wall/door must NOT be visible — it is directly behind the camera."
    ),
    'View-Center-To-Entrance': (
        "Camera at center of room, looking toward the entrance wall (low Y). "
        "Left/right are SWAPPED vs View-From-Entrance (image-left wall is now image-right). "
        "Entrance door fills the mid-background — it should look closer than in View-To-Entrance. "
        "Far wall must NOT be visible — it is directly behind the camera."
    ),
    'View-Center-To-Left': (
        "Camera at center of room, looking toward the image-left wall (x=0), square-on. "
        "Entrance-side objects (low Y) appear on image-left; far-side objects (high Y) appear on image-right. "
        "The image-left wall fills the mid-background — it should look closer than in View-From-Right-Wall. "
        "The image-right wall must NOT be visible — it is directly behind the camera."
    ),
    'View-Center-To-Right': (
        "Camera at center of room, looking toward the image-right wall (x=1), square-on. "
        "Entrance-side objects (low Y) appear on image-right; far-side objects (high Y) appear on image-left. "
        "The image-right wall fills the mid-background — it should look closer than in View-From-Left-Wall. "
        "The image-left wall must NOT be visible — it is directly behind the camera."
    ),
    'View-By-Far-Wall': (
        "The room is cut ~1.5 m before the far wall / window side; the camera looks at the far wall square-on. "
        "Left/right orientation SAME as View-From-Entrance (no mirroring). "
        "The far wall is framed whole, corner to corner and floor to ceiling — window panes and far-wall details are the dominant subject. "
        "No mid-room furniture should be visible — it is cut away. "
        "Entrance wall/door must NOT be visible."
    ),
    'View-Opposite': (
        "Camera three quarters of the way along View-Primary's direction, looking back: left/right are SWAPPED. What "
        "lined View-Primary's image-left now lines the image-right and vice versa; what was behind the View-Primary "
        "camera is in the distance ahead."
    ),
    'View-Ortho-Primary': (
        "Camera on the image-left side at mid-depth, turned 90° RIGHT of View-Primary: what lined View-Primary's "
        "image-right side (e.g. the near facade) is straight ahead, seen head-on across the place; View-Primary's "
        "distance runs off to the image-LEFT."
    ),
    'View-Ortho-Opposite': (
        "Camera on the image-right side at mid-depth, turned 90° LEFT of View-Primary: what lined View-Primary's "
        "image-left side (e.g. the far side of the street) is straight ahead, seen head-on across the place; "
        "View-Primary's distance runs off to the image-RIGHT."
    ),
    'View-Primary-Ortho-Wide': (
        "Camera on the curb of View-Primary's image-left side, near its camera, turned about 55° right of it on a "
        "24 mm lens: what lined View-Primary's image-right side runs across the frame at a three-quarter angle, its "
        "stretch nearest the camera large at the image-right, receding to the image-LEFT into View-Primary's "
        "distance; a long run of that side, its landmarks in View-Primary's order."
    ),
    'View-Primary-Opposite-Ortho-Wide': (
        "Camera on the curb of View-Primary's image-right side, three quarters along, turned about 125° left of it "
        "on a 24 mm lens: what lined View-Primary's image-left side runs across the frame at a three-quarter angle, "
        "its stretch nearest the camera large at the image-right, receding to the image-LEFT back toward the "
        "View-Primary camera; a long run of that side, its landmarks in View-Primary's order."
    ),
    **{s: (f"Camera just inside the roof's {e.lower()} edge, 3 m above the deck, looking out over it and down: "
           "that edge's parapet or rim crosses the lower frame, what lies beyond and below it fills the rest (the "
           "street, the facades across, neighbouring roofs); the rest of the roof is behind the camera. "
           if way == 'Out' else
           f"Camera hovering outside the roof's {e.lower()} edge, 5 m above the deck, looking down onto the roof "
           "across that edge: its parapet in the foreground, the whole deck beyond with every chimney, skylight and "
           "hatch at its View-Primary place and size, then the far edges. ") + f"{_TURN[f][0].upper()}{_TURN[f][1:]}."
       for s, (e, way, f) in ROOFTOP_EDGE_VIEWS.items()},
    **{z: (f"Exact 2× telephoto zoom (centre 50%×50% crop) from the same camera position and heading as {p}. "
           f"The reference image is already the 2× centre crop of {p}: every structure, seat row, bench, opening, "
           f"material, colour, lighting fixture and angle must match it 1-to-1 at twice the scale; nothing shifted, "
           f"widened, pulled back, added or removed.")
       for z, p in ZOOM_VIEWS.items()},
    'View-By-Entrance': (
        "The room is cut ~1.5 m before the entrance wall; the camera looks at the entrance wall square-on. "
        "Left/right are SWAPPED vs View-From-Entrance — same mirroring as View-To-Entrance. "
        "The entrance wall is framed whole, corner to corner and floor to ceiling, the door whole in it. "
        "No mid-room furniture should be visible — it is cut away. "
        "Far wall must NOT be visible."
    ),
}

# Room-view QA correction bands. Integer scores are compared against these
# thresholds, so the pass mark must be 9: at 8 the view is still fixable with
# targeted edits, and 5–7 needs an instructed re-render. A pass mark of 7
# would make the targeted-edit band unreachable.
ROOM_QA_PASS_THRESHOLD = 9
ROOM_QA_FULL_REGEN_BELOW = 5
ROOM_QA_INSTRUCTION_UNTIL = 7
OPENING_OFF = 0.1  # of the frame: a judge's reading of a point is a few hundredths off
PLATE_OPENING_OFF, PLATE_PASS = 0.2, 8  # a plate is a look reference: its panel's sketch places the opening
# A re-render trades one known local defect for new unknown ones; edit instead.
ROOM_QA_MAX_LOCAL_EDITS = 3

ROOM_QA_ACTIONS = (
    'accept',
    'targeted_edit',
    'regenerate_with_instructions',
    'regenerate',
    'blocked',
)


def decide_room_view_action(
    score: float,
    *,
    pass_threshold: int = ROOM_QA_PASS_THRESHOLD,
    full_regen_below: int = ROOM_QA_FULL_REGEN_BELOW,
    instruction_until: int = ROOM_QA_INSTRUCTION_UNTIL,
) -> str:
    """Map the worst room-view score onto a deterministic correction action.

    < 5      → regenerate (clear accumulated corrections and start over)
    5–7      → regenerate_with_instructions (append corrections)
    8        → targeted_edit (edit the delivered image)
    >= 9     → accept

    The bands are expressed on the *minimum* of the style, architecture and
    geometry scores: one badly wrong dimension is enough to fail the view.
    """
    if score >= pass_threshold:
        return 'accept'
    if score > instruction_until:
        return 'targeted_edit'
    if score >= full_regen_below:
        return 'regenerate_with_instructions'
    return 'regenerate'


def _coerce_score(value: Any, default: int = 0) -> int:
    try:
        return max(0, min(10, int(round(float(value)))))
    except (TypeError, ValueError):
        return default


def _issue_to_text(issue: Any) -> str:
    if isinstance(issue, str):
        return issue
    if not isinstance(issue, dict):
        return str(issue)
    category = str(issue.get('category') or '').strip()
    observed = str(issue.get('observed') or '').strip()
    expected = str(issue.get('expected') or '').strip()
    obj = str(issue.get('object') or '').strip()
    if observed or expected:
        subject = f"{obj}: " if obj else ''
        text = f"{subject}{observed or '?'}"
        if expected:
            text += f" (expected: {expected})"
    else:
        text = str(issue.get('details') or issue.get('target') or '').strip() or 'unspecified issue'
    return f"[{category}] {text}" if category else text


def _is_local_fix(issue_details: list[dict], edit_instructions: list[dict]) -> bool:
    """True when the judge's edit ops cover a small, object-level defect set."""
    if not 0 < len(edit_instructions) <= ROOM_QA_MAX_LOCAL_EDITS:
        return False
    return not any(
        issue.get('severity') == 'high' and issue.get('category') in ('style', 'geometry')
        for issue in issue_details
    )


def normalize_room_view_qa(
    result: dict,
    *,
    pass_threshold: int = ROOM_QA_PASS_THRESHOLD,
    api_error: bool = False,
) -> dict:
    """Normalise a QA response to the current contract, keeping old keys usable.

    The judge is asked for style/architecture/geometry scores and an action, but
    older backends and test doubles may return only ``consistency_score`` and
    ``geometry_score``. Both shapes land here, so callers see one structure.
    """
    raw = dict(result or {})
    style = _coerce_score(raw.get('style_score', raw.get('consistency_score', 0)))
    architecture = _coerce_score(
        raw.get('architecture_score', raw.get('consistency_score', style))
    )
    geometry = _coerce_score(raw.get('geometry_score', style))
    overall = min(style, architecture, geometry)

    if api_error or raw.get('api_error'):
        action = 'blocked'
        status = 'blocked'
    else:
        action = decide_room_view_action(overall, pass_threshold=pass_threshold)
        status = 'passed' if action == 'accept' else 'failed'

    raw_issues = raw.get('issues') or []
    if not isinstance(raw_issues, list):
        raw_issues = [raw_issues]
    issues = [_issue_to_text(issue) for issue in raw_issues]
    issue_details = [issue for issue in raw_issues if isinstance(issue, dict)]

    edit_instructions = raw.get('edit_instructions') or []
    if not isinstance(edit_instructions, list):
        edit_instructions = []
    edit_instructions = [i for i in edit_instructions if isinstance(i, dict)]
    if action == 'regenerate_with_instructions' and _is_local_fix(issue_details, edit_instructions):
        action = 'targeted_edit'
    # Nothing to act on (no issue, edit or re-render asked) is a pass, as only low-severity issues are: re-rendering a
    # verdict with nothing in it only draws another score. A fix the judge wrote is acted on.
    actionable = edit_instructions or raw.get('regeneration_prompt') or raw.get('edit_prompt')
    if (action not in ('accept', 'blocked') and overall >= ROOM_QA_INSTRUCTION_UNTIL
            and (not issues and not actionable
                 or issue_details and all(i.get('severity') == 'low' for i in issue_details))):
        action, status = 'accept', 'passed'

    normalized = {
        'style_score': style,
        'architecture_score': architecture,
        'geometry_score': geometry,
        'overall_score': overall,
        'action': action,
        'status': status,
        # Compatibility aliases used by the legacy QA/refine loop.
        'consistency_score': min(style, architecture),
        'needs_regeneration': action not in ('accept', 'blocked'),
        'issues': issues,
        'issue_details': issue_details,
        'regeneration_prompt': str(raw.get('regeneration_prompt') or '').strip(),
        'edit_instructions': edit_instructions,
        'edit_prompt': str(raw.get('edit_prompt') or '').strip(),
        'api_error': bool(api_error or raw.get('api_error')),
    }
    if raw.get('error'):
        normalized['error'] = str(raw['error'])
    return normalized


# ---------------------------------------------------------------------------
# Room view QA
# ---------------------------------------------------------------------------
def _room_qa_output_spec(threshold: int) -> str:
    """Shared output contract for every room-view QA prompt (fields, bands, edits)."""
    return f"""**overall_score**: the minimum of style_score, architecture_score and geometry_score.

**action**: choose the correction band that matches overall_score:
- "regenerate" when overall_score < 5 — start over from the description/truth views
- "regenerate_with_instructions" when 5–7 — re-render with explicit corrections
- "targeted_edit" when overall_score is 8, or 5–7 when every issue is a local
  object fix (at most {ROOM_QA_MAX_LOCAL_EDITS} edit operations) — fix the delivered image with edits
- "accept" when overall_score >= {threshold}

**issues**: One object per distinct problem. Be specific. Room references fix layout and
  look, not set dressing: do NOT report objects smaller than ~30 cm (cups, cutlery, pens,
  mice, keyboards, papers, clipboards, stencil text) or fixture counts that do not change
  the look of the room. A reference id printed as lettering (e.g. "GUO-CRATE SEAT" on a crate)
  is a "medium" style issue to remove; never require such lettering.
  category: "style", "architecture" or "geometry"
  severity: "high" — opening, wall, large furniture or equipment missing, added or on the
  wrong side; a door hinged, handled or swinging on the wrong side; wrong material, camera
  or room. "medium" — a large object misplaced or
  misoriented. "low" — anything else, including the order or count of items on a counter,
  shelf or rail. A view whose issues are all "low" is accepted.
  object: the element name (e.g. "floor", "server-rack-row", "entrance door")
  expected: what the truth views/sketch require
  observed: what the evaluated image actually shows
  Examples:
    {{"category":"style","severity":"high","object":"floor","expected":"dark concrete","observed":"light oak parquet"}}
    {{"category":"architecture","severity":"high","object":"sofa","expected":"image-right","observed":"image-left"}}
    {{"category":"geometry","severity":"high","object":"background wall","expected":"far wall","observed":"entrance door"}}

**regeneration_prompt**: Precise fix instructions for a full re-render.
  State BOTH material corrections AND spatial/position corrections as separate sentences.
  Name exact objects and their required position (image-left / image-right / background / foreground).
  Example: "Far wall must be white plaster not brick. Sofa must appear on image-right not image-left."
  Empty string for accept/targeted_edit.

**edit_instructions**: Targeted image edits. Fill them whenever overall_score >= 5 and
  the defects are object-level (an extra, missing, misplaced, rotated or wrongly coloured
  object), even if you chose "regenerate_with_instructions". Leave empty for global
  defects: wrong materials across surfaces, wrong camera position, wrong room.
  One object per operation:
  - op: "remove" | "add" | "move" | "rotate" | "replace" | "recolor" | "resize"
  - target: the object to change
  - from: current state or position (empty string when not applicable)
  - to: required state or position (empty string when not applicable)
  - details: extra visual detail for the editor (empty string when not applicable)
  Examples:
    {{"op":"remove","target":"extra chair","from":"image-left foreground","to":"","details":""}}
    {{"op":"move","target":"wooden crate","from":"image-left wall","to":"image-right wall, 1 m from entrance","details":"keep size and material"}}
    {{"op":"rotate","target":"console desk","from":"facing entrance","to":"facing far wall","details":""}}
  Empty array for accept and "regenerate".

**edit_prompt**: One self-contained instruction for the image editor, built from
  edit_instructions. It must say to keep everything else pixel-identical: same camera,
  same framing, same materials and lighting. Empty string when edit_instructions is empty.
"""


def _call_room_qa(llm: BaseLLM, image_content: list, prompt: str, label: str) -> tuple[dict, bool]:
    """Run the room QA judge; an API failure is reported, never scored."""
    try:
        return llm.analyze_image(image=image_content, prompt=prompt, schema=ROOM_VIEW_QA_SCHEMA), False
    except Exception as e:
        logger.error(f"  ❌ room QA error ({label}): {e}")
        return {
            'api_error': True,
            'error': str(e)[:200],
            'issues': [{'category': 'geometry', 'severity': 'high', 'object': 'qa',
                        'expected': 'a QA response', 'observed': f'API_ERROR: {str(e)[:200]}'}],
        }, True


_ROOM_STYLE_CHECKS = """- Wall surfaces: material, color, texture, finish (tile vs plaster vs brick, etc.)
- Floor: material, pattern, color
- Ceiling: height, material, fixtures
- Lighting: fixture type, position, color temperature
- Windows and doors: frame style, glazing, proportions"""
_OUTDOOR_STYLE_CHECKS = """- Facades: material, color, storeys, signage style, awnings, window rhythm
- Ground: roadway, lane markings, curbs, sidewalk paving, grass/sand/soil
- Sky, weather, time of day, sun direction and shadow length
- Street furniture and vegetation: lamps, signs, benches, trees — type and style
- Era: vehicles, signage and fixtures belong to the same period"""


def _cap(result: dict, score: str, cap: int, threshold: int) -> None:
    result[score] = min(result[score], cap)
    result['overall_score'] = min(result['style_score'], result['architecture_score'], result['geometry_score'])
    result['action'] = decide_room_view_action(result['overall_score'], pass_threshold=threshold)
    result['consistency_score'] = min(result['style_score'], result['architecture_score'])
    result['needs_regeneration'] = result['action'] not in ('accept', 'blocked')
    result['status'] = 'passed' if result['action'] == 'accept' else 'failed'


def _climb_question(ways: dict[str, str]) -> str:
    """Asked on its own: a mirrored bank scored 9 of 10 with its path climbing the other way."""
    return ('' if not ways else
            f"## CLIMBS\n{', '.join(ways)}: fill climbs_seen for each, from the evaluated image ALONE, before you score. Find "
            "its lowest visible step and its highest, and say toward which side of the image it rises; 'not visible' when it "
            "is out of frame or its steps cannot be told.\n\n")


def apply_climbs(result: dict, seen: Any, ways: dict[str, str], threshold: int) -> dict:
    """A climb seen to rise opposite to the anchors' way (climbs) fails the geometry: the image is mirrored there. A
    quarter off is the judge's reading of a slant."""
    if result.get('api_error') or not isinstance(seen, list):
        return result
    opposite = dict(zip(CLIMB_WAYS, (CLIMB_WAYS[i] for i in (1, 0, 3, 2))))
    for entry in (e for e in seen if isinstance(e, dict)):
        name, up = entry.get('object'), entry.get('up')
        if name not in ways or up != opposite[ways[name]]:
            continue
        issue = {'category': 'geometry', 'severity': 'high', 'object': name, 'expected': f'climbs {ways[name]}',
                 'observed': f'climbs {up}: mirrored'}
        result['issues'] = [_issue_to_text(issue), *result.get('issues', [])]
        result['issue_details'] = [issue, *result.get('issue_details', [])]
        result['edit_instructions'] = []  # no local edit turns a bank round
        result['regeneration_prompt'] = (f"{result.get('regeneration_prompt') or ''} {name} must go UP {ways[name]}, "
                                         "its foot at the other end: the image is mirrored.").strip()
        _cap(result, 'geometry_score', ROOM_QA_INSTRUCTION_UNTIL - 1, threshold)
    return result


def _opening_question(at: dict[str, tuple[float, float]]) -> str:
    return ('' if not at else
            f"## OPENINGS\n{', '.join(at)}: fill openings_seen for each, from the evaluated image ALONE, before you score: the "
            "centre of the opening itself, not of the rock or wall round it.\n\n")


def apply_openings(result: dict, seen: Any, at: dict[str, tuple[float, float]], threshold: int, off: float = OPENING_OFF) -> dict:
    """An opening drawn over `off` of the frame from where the plan has it (room_sketch.openings) fails the geometry,
    whatever the score: each panel sketch shows it where the plan has it."""
    if result.get('api_error') or not isinstance(seen, list):
        return result
    for entry in (e for e in seen if isinstance(e, dict) and e.get('visible') and e.get('object') in at):
        name, (x, y) = entry['object'], at[entry['object']]
        if not all(isinstance(entry.get(k), (int, float)) and 0 <= entry[k] <= 1 for k in ('img_x', 'img_y')) \
                or max(abs(entry['img_x'] - x), abs(entry['img_y'] - y)) <= off:
            continue
        issue = {'category': 'geometry', 'severity': 'high', 'object': name, 'expected': f'centre at img_x {x:.2f}, img_y {y:.2f}',
                 'observed': f"centre at img_x {entry['img_x']:.2f}, img_y {entry['img_y']:.2f}"}
        result['issues'] = [_issue_to_text(issue), *result.get('issues', [])]
        result['issue_details'] = [issue, *result.get('issue_details', [])]
        result['edit_instructions'] = []
        result['regeneration_prompt'] = (f"{result.get('regeneration_prompt') or ''} The centre of {name} is at img_x {x:.2f}, "
                                         f"img_y {y:.2f} of the image.").strip()
        _cap(result, 'geometry_score', ROOM_QA_INSTRUCTION_UNTIL - 1, threshold)
    return result


def _berth_question(berths: dict[str, tuple[float, float]]) -> str:
    return ('' if not berths else
            '## BERTHS\nFill berths_seen for each, from the evaluated image ALONE, before you score: what lies there, open water or dry '
            'ground (pebbles, sand, rock, also wet)?\n' + '\n'.join(f'{name}: img_x {x:.2f}, img_y {y:.2f}' for name, (x, y) in berths.items()) + '\n\n')


def _fail(result: dict, score: str, issue: dict, fix: str, threshold: int) -> None:
    issue = {'severity': 'high', **issue}
    result['issues'] = [_issue_to_text(issue), *result.get('issues', [])]
    result['issue_details'] = [issue, *result.get('issue_details', [])]
    result['regeneration_prompt'] = f"{result.get('regeneration_prompt') or ''} {fix}".strip()
    _cap(result, score, ROOM_QA_INSTRUCTION_UNTIL - 1, threshold)


def apply_berths(result: dict, seen: Any, berths: dict[str, tuple[float, float]], threshold: int) -> dict:
    """Dry ground where a boat is to float fails the geometry, whatever the score."""
    if result.get('api_error') or not isinstance(seen, list):
        return result
    for name in [e['object'] for e in seen if isinstance(e, dict) and e.get('object') in berths and e.get('on') == 'dry ground']:
        x, y = berths[name]
        _fail(result, 'geometry_score', {'category': 'geometry', 'object': name, 'observed': 'dry ground',
                                         'expected': f'open water at img_x {x:.2f}, img_y {y:.2f}'},
              f'The water reaches over img_x {x:.2f}, img_y {y:.2f} of the image and all round it, the shore behind it.', threshold)
    return result


def _stage_question(stage: dict[str, str]) -> str:
    return ('' if not stage else
            '## STAGE\nThe action stands on and beside these. Fill stage_seen for each before you score: would a viewer who cuts '
            'from a source view to the photograph take it for the same one? "a detail differs": yes, though its outline, its depth or its '
            'cracks are not quite those, as another side of it shows. "another shape": no, a cave twice as big, a slope gone flat or built '
            'as steps. "another height": at the level of the beach, not over it. "missing": not there.\n' + '\n'.join(f'{name}: {says}' for name, says in stage.items()) + '\n\n')


_STAGE_LOST = ('another shape', 'another height', 'missing')


def apply_stage(result: dict, seen: Any, stage: dict[str, str], threshold: int) -> dict:
    """A landmark the action stands at, not the one of the source views, fails the architecture, whatever the score."""
    if result.get('api_error') or not isinstance(seen, list):
        return result
    for e in [e for e in seen if isinstance(e, dict) and e.get('object') in stage and e.get('is') in _STAGE_LOST]:
        _fail(result, 'architecture_score', {'category': 'architecture', 'object': e['object'], 'expected': 'as in the source views',
                                             'observed': e['is']},
              f"{e['object']} as the source views show it: {stage[e['object']]}", threshold)
    return result


def _camera_question(boxes: dict[str, tuple]) -> str:
    return ('## CAMERA\nFrom the photograph ALONE, before you score: horizon_seen, the line where sea or plain meets the sky, not '
            "visible when rock, trees or buildings hide it all or it is out of frame"
            + (f"; boxes_seen, the box round each of these as far as it shows: {', '.join(boxes)}. Of a cave, arch or door, the opening "
               'itself' if boxes else '') + '.\n\n')


HORIZON_OFF, SIZE_OFF = 0.12, 0.75  # of the frame; the median size of the landmarks, as a share of the sketch's or the inverse


def apply_camera(result: dict, seen: dict, horizon: float, boxes: dict[str, tuple], threshold: int) -> dict:
    """A horizon or landmark sizes that are not the sketch's: shot from another height, tilt or distance, people would stand in
    it at a wrong scale. horizon: where the camera has it, out of 0-1 when out of frame."""
    if result.get('api_error'):
        return result
    line = seen.get('horizon_seen')
    if isinstance(line, dict) and line.get('visible') and isinstance(y := line.get('img_y'), (int, float)) and abs(y - horizon) > HORIZON_OFF:
        where = 'above the frame: no horizon, no sky' if horizon < 0 else 'below the frame' if horizon > 1 else f'at img_y {horizon:.2f}'
        _fail(result, 'geometry_score', {'category': 'geometry', 'object': 'horizon', 'expected': where, 'observed': f'at img_y {y:.2f}'},
              f"The horizon is {where}: the camera looks {'down' if horizon < y else 'up'} more.", threshold)
    ratios = []
    for e in seen.get('boxes_seen') or []:
        if isinstance(e, dict) and e.get('object') in boxes and all(isinstance(e.get(k), (int, float)) for k in ('x0', 'y0', 'x1', 'y1')):
            x0, y0, x1, y1 = boxes[e['object']]
            if (area := (e['x1'] - e['x0']) * (e['y1'] - e['y0'])) > 0:
                ratios.append(math.sqrt(area / ((x1 - x0) * (y1 - y0))))
    if len(ratios) > 1 and not SIZE_OFF <= (size := statistics.median(ratios)) <= 1 / SIZE_OFF:
        _fail(result, 'geometry_score', {'category': 'geometry', 'object': 'camera', 'expected': "landmarks as large as the sketch's",
                                         'observed': f'{size:.1f} of their size'},
              f"The camera is {'too far' if size < 1 else 'too near'}: every landmark is {1 / size:.1f} times as large as here.", threshold)
    return result


def _sign_question(signs: list[str]) -> str:
    return ('' if not signs else
            f"## SIGNS\n{', '.join(signs)}: what this place is known by. Fill signs_seen for each, from the image ALONE, before "
            "you score: 'clear', 'partly' (cut by the frame or half hidden), or 'not visible'.\n\n")


def apply_signs(result: dict, seen: Any, signs: list[str], threshold: int) -> dict:
    """A sign of the place the image does not show fails it: a bank known by its fig tree passed at 9 without one."""
    if result.get('api_error') or not isinstance(seen, list):
        return result
    if lost := [s for s in signs if any(isinstance(e, dict) and e.get('object') == s and e.get('seen') == 'not visible' for e in seen)]:
        issues = [{'category': 'architecture', 'severity': 'high', 'object': s, 'expected': 'in clear view', 'observed': 'not visible'}
                  for s in lost]
        result['issues'] = [*map(_issue_to_text, issues), *result.get('issues', [])]
        result['issue_details'] = [*issues, *result.get('issue_details', [])]
        result['edit_instructions'] = []
        result['regeneration_prompt'] = f"{result.get('regeneration_prompt') or ''} Show in clear view: {', '.join(lost)}.".strip()
        _cap(result, 'architecture_score', ROOM_QA_INSTRUCTION_UNTIL - 1, threshold)
    return result


def analyze_plate(llm: BaseLLM, img: Image.Image, sources: list[tuple[str, Image.Image]], sketch: Image.Image, place: str,
                  at: dict[str, tuple[float, float]], berths: dict[str, tuple[float, float]], stage: dict[str, str],
                  horizon: float, boxes: dict[str, tuple]) -> dict:
    """Is a plate (refs.plates) the same place as the source views, with room for the action, and what to edit in it to
    match: analyze_room_view's verdict, `edit_prompt` the answer to the last. at: as there; berths: where in the frame
    boats are to float; stage: the landmarks the action stands at, with what each is; horizon, boxes: as
    the sketch's camera has them."""
    views = ' and '.join(name for name, _ in sources)
    prompt = f"""You match pictures of one film location. {views} ARE the place. The LAYOUT SKETCH is a new camera there, in rough
blocks. The PHOTOGRAPH was made for that camera; it will stand in a film next to {views}. Call the images by these names, never by
a number.

{place}

## 1. DOES IT LOOK LIKE THE SAME PLACE?
Take the landmarks one by one. Find each in the image its true_look_in names, then in the photograph: the same rock, building or
tree from another side, or another one? Compare outline, proportions, number of parts, material, colour, cracks and stains, then
light and weather. A landmark of another shape is a "high" architecture issue, also when it repeats the sketch's blocks: a natural
slope built as a staircase, a cave drawn as a masonry arch, a boulder that became a ball on a pedestal. So is one that is there
twice, or a large one that is not listed.

## 2. DOES IT HOLD THE ACTION?
Camera height, heading, and where each landmark, the water and the open ground lie are the sketch's, and each landmark's `where`.
What keep_clear names that is missing, covered or cropped is a "high" geometry issue.

## 3. WHAT SHOULD BE EDITED IN THE PHOTOGRAPH TO MATCH?
The image editor can zoom out or in, widen the frame, add, remove, move and resize objects, change a shape or a surface.
Always prefer an edit. edit_prompt: one self-contained instruction that fixes every issue, most visible first, saying for each
landmark what it must look like in words, the image that shows it, and where in the frame it stands. Leave edit_instructions empty.
regeneration_prompt: the same corrections as statements about the finished picture.

## SCORES, 0-10
style_score: materials, colours, light, weather. architecture_score: the answer to 1. geometry_score: the answer to 2.
10 = nothing to edit; 8 = a viewer sees one place, a detail differs; 5 = one main landmark is another one; 2 = another place.
An issue has a category ("style", "architecture", "geometry") and a severity: "high" when a viewer cutting between the
pictures would notice, "low" when only a side-by-side comparison shows it.
{_opening_question(at)}{_berth_question(berths)}{_stage_question(stage)}{_camera_question(boxes)}"""
    content = [part for name, view in sources for part in (f'# {name}\n', view)] + ['\n# LAYOUT SKETCH\n', sketch, '\n# PHOTOGRAPH\n', img]
    result, api_error = _call_room_qa(llm, content, prompt, 'plate')
    judged = apply_openings(normalize_room_view_qa(result, pass_threshold=PLATE_PASS, api_error=api_error),
                            result.get('openings_seen'), at, PLATE_PASS, PLATE_OPENING_OFF)
    judged = apply_berths(judged, result.get('berths_seen'), berths, PLATE_PASS)
    judged = apply_stage(judged, result.get('stage_seen'), stage, PLATE_PASS)
    return apply_camera(judged, result, horizon, boxes, PLATE_PASS)


def analyze_room_view(
    llm: BaseLLM,
    view_img: Image.Image,
    source_views: list[tuple[str, Image.Image]],
    view_suffix: str,
    visual_desc: str,
    threshold: int = ROOM_QA_PASS_THRESHOLD,
    anchor_points: dict | None = None,
    expected_aspect: str | None = None,
    sketch_img: Image.Image | None = None,
    enforce_aspect: bool = True,
    at: dict[str, tuple[float, float]] | None = None,
) -> dict:
    """Score a room view against one or more truth source views using a vision LLM.

    source_views — list of (suffix, image) pairs used as ground truth.
    expected_aspect — optional physical framing ratio (e.g. "16:9"). When set,
    a deterministic pre-check adds an issue and fails the geometry score if the
    delivered image does not match it.
    sketch_img — optional bare 3D sketch for this exact view. It is passed as
    geometry-only truth (camera, occlusion, placement), so the judge does not
    penalise objects the sketch camera intentionally hides.
    enforce_aspect — when False, a framing mismatch is reported in ``issues``
    but does not lower the score (used for the base-truth view, which must not
    be force-regenerated).
    at — where the plan puts the view's openings (room_sketch.openings).
    Returns a normalized QA dict: style/architecture/geometry/overall scores,
    action band, compatibility aliases (consistency_score, needs_regeneration),
    structured edit instructions, and an ``api_error`` flag when the judge
    failed. On API error the action is ``blocked`` and needs_regeneration is
    False so callers keep the existing PNG.
    """
    outdoor = view_suffix in _OUTDOOR_TRUTH_SOURCES
    place = 'outdoor location' if outdoor else 'room'
    spatial_rule = f"{_VIEW_SPATIAL_RULES.get(view_suffix, '')} {view_rule(view_suffix)}".strip()
    anchor_block = (
        _anchor_visibility_block(
            anchor_points, view_suffix, camera_inset_m=0.0 if outdoor else WALL_INSET_M,
            room_height_m=resolve_room_height_m(anchor_points, visual_desc)[0],
        )
        if anchor_points else ''
    )
    ways = climbs(anchor_points, view_suffix) if anchor_points else {}
    n_sources = len(source_views)
    sketch_index = n_sources + 1 if sketch_img is not None else None
    eval_index = n_sources + (2 if sketch_img is not None else 1)

    expected_ratio = None
    aspect_issue = None
    if expected_aspect:
        try:
            exp_w, exp_h = (int(part) for part in expected_aspect.split(':'))
            expected_ratio = exp_w / exp_h
        except (ValueError, ZeroDivisionError):
            expected_ratio = None
    if expected_ratio:
        actual_ratio = view_img.width / view_img.height
        if abs(math.log(actual_ratio / expected_ratio)) > math.log(1.12):
            aspect_issue = (
                f"Image aspect ratio is {view_img.width}x{view_img.height} "
                f"({actual_ratio:.2f}:1); this view should be {expected_aspect} "
                f"({expected_ratio:.2f}:1)."
            )
    framing_block = ''
    if expected_ratio:
        framing_block = (
            f"\n## EXPECTED FRAMING\n"
            f"This {place} view must use aspect ratio {expected_aspect} "
            f"({expected_ratio:.2f}:1). The supplied image is "
            f"{view_img.width}x{view_img.height} "
            f"({view_img.width / view_img.height:.2f}:1).\n"
        )
    single = n_sources == 1
    sources_list = '\n'.join(
        f'  - Image {i + 1}: "{s}"' for i, (s, _) in enumerate(source_views)
    )
    truth_label = f'Image 1 ("{source_views[0][0]}")' if single else f'Images 1–{n_sources}'
    sketch_section = ''
    if sketch_img is not None and outdoor:
        sketch_section = (
            f"\n## GEOMETRY SKETCH — authoritative for THIS view, not materials\n"
            f"Image {sketch_index} is a bare 3D sketch of the view under evaluation, from its own camera. "
            "Use it for camera position, heading, perspective, and the "
            "left/right/ahead placement of facades, curbs, landmarks and street furniture. Buildings "
            "are plain full-height slabs and the sky is blank; ignore its lines, fills and missing "
            "detail as style.\n"
        )
    elif sketch_img is not None:
        sketch_section = (
            f"\n## GEOMETRY SKETCH — authoritative for THIS view, not materials\n"
            f"Image {sketch_index} is a bare 3D sketch of the view under evaluation. "
            "Use it for camera angle, perspective, foreshortening, occlusion, and "
            "the left/right/background placement of objects, and for the floor between "
            "them: furniture pushed against a wall or window the sketch keeps clear of "
            "it is a geometry defect. It carries no "
            "materials, colors or lighting; ignore its lines and fills as style. "
            f"Wall views are cut {WALL_INSET_M:.1f} m inside the camera wall, Center and By "
            "views at their station, and the sketch camera may stand behind that cut, "
            "outside the room (fourth wall removed). An object the sketch hides — before the cut, or because the "
            "camera sits inside it — must NOT be reported as missing from the "
            "evaluated image.\n"
        )
    prompt = f"""You are a QA supervisor for an AI film production pipeline.
Your task: evaluate a {place.upper()} VIEW image for material consistency and spatial correctness.

## TRUTH VIEW(S) — authoritative ground truth for this {place}
{sources_list}
{sketch_section}
## VIEW UNDER EVALUATION
Image {eval_index} is "{view_suffix}" — a different camera angle {'of the same location' if outdoor else 'inside the same room'}.

## REQUIRED GEOMETRY FOR "{view_suffix}"
{spatial_rule}

## {place.upper()} DESCRIPTION
{visual_desc}
{anchor_block}{framing_block}
## SCORING

Score three independent dimensions. The pipeline takes the MINIMUM of the three,
so a single badly wrong dimension fails the view.

**style_score** (0–10): Do materials, colors, textures, finishes, lighting fixtures
and color temperature match {truth_label}?
{_OUTDOOR_STYLE_CHECKS if outdoor else _ROOM_STYLE_CHECKS}
10 = identical style. 0 = clearly a different {place} style.

**architecture_score** (0–10): Is it the SAME {place}, the SAME architecture and the SAME set of objects?
- Same walls, structural features, doors, windows
- Same furniture and equipment: identity, material, COUNT
- Positions must be re-mapped per the spatial rules above (e.g., a sofa on
  image-left in View-From-Entrance must appear on image-right in View-To-Entrance)
10 = identical architecture. 0 = wrong {place}, missing/extra major structures or furniture.

**geometry_score** (0–10): Is the camera angle geometrically correct for "{view_suffix}"?
Check: {'what lies ahead (facade, street, landmark)' if outdoor else 'background wall identity'}, left/right orientation, foreshortening/depth.
Use REQUIRED GEOMETRY above. Score 0 if the wrong {'side' if outdoor else 'wall'} is in the background or the
spatial orientation is impossible for this camera position.

When the geometry sketch and a truth view disagree about whether an object is
visible in THIS view, follow the sketch: it encodes this camera's occlusion.
Truth views remain authoritative for materials, colors and object identity.

The truth views outrank the {place.upper()} DESCRIPTION. Where the text and a truth view
disagree about something the truth view shows (which end of a counter an item sits
at, the order of goods on a shelf or rail, a count), require what the truth view shows,
re-mapped for this camera, and do not report the text. Use the description only for
what no truth view shows.

{_climb_question(ways)}{_opening_question(at or {})}{_room_qa_output_spec(threshold)}"""
    image_content: list = []
    for i, (suffix, img) in enumerate(source_views):
        image_content.append(f"# SOURCE VIEW {i + 1}: {suffix}\n")
        image_content.append(img)
    if sketch_img is not None:
        image_content.append(f"\n# GEOMETRY SKETCH: {view_suffix}\n")
        image_content.append(sketch_img)
    image_content.append(f"\n# VIEW TO EVALUATE: {view_suffix}\n")
    image_content.append(view_img)

    result, api_error = _call_room_qa(llm, image_content, prompt, view_suffix)

    result = apply_openings(apply_climbs(normalize_room_view_qa(result, pass_threshold=threshold, api_error=api_error),
                                         result.get('climbs_seen'), ways, threshold), result.get('openings_seen'), at or {}, threshold)

    if aspect_issue:
        issues = [aspect_issue] + [i for i in result.get('issues', []) if i != aspect_issue]
        result['issues'] = issues
        result.setdefault('issue_details', []).append({
            'category': 'geometry',
            'severity': 'high',
            'object': 'framing',
            'expected': f'{expected_aspect} ({expected_ratio:.2f}:1)',
            'observed': f'{view_img.width}x{view_img.height} '
                        f'({view_img.width / view_img.height:.2f}:1)',
        })
        if enforce_aspect and not result['api_error']:
            # A wrong frame is a deterministic geometry failure: it cannot be
            # edited away and the score must drop below the pass mark.
            _cap(result, 'geometry_score', max(0, threshold - 1), threshold)
        fix = (
            f"Re-render at {expected_aspect}; the delivered image is "
            f"{view_img.width}x{view_img.height}."
        )
        prior = (result.get('regeneration_prompt') or '').strip()
        result['regeneration_prompt'] = f"{prior} {fix}".strip()
        result['aspect_issue'] = aspect_issue
    return result


_STYLE_ANCHOR_CHECK = """
- STYLE ANCHOR: the {place} must look like the attached anchor, another {place} of the same {complex}: its
  materials, palette, lighting fixtures, signage, wear and era. Its layout, objects, size and camera differ by
  design and are no issue. A clear departure caps style_score at 7: report it as a "high" style issue naming the
  anchor's material or colour as expected, with edit_instructions that restyle each surface that departs."""


def _style_anchor(style_img: Image.Image | None, place: str, complex_name: str) -> tuple[str, list]:
    """(the style_score check, the image block) for a complex member judged against its anchor; empty without one."""
    if style_img is None:
        return '', []
    return (_STYLE_ANCHOR_CHECK.format(place=place, complex=complex_name or 'building'),
            [f"# STYLE ANCHOR (another {place} of the same {complex_name or 'building'}: its look only)\n", style_img])


def analyze_room_description(
    llm: BaseLLM,
    view_img: Image.Image,
    visual_desc: str,
    named_positions: list[dict] | None = None,
    threshold: int = ROOM_QA_PASS_THRESHOLD,
    sketch_img: Image.Image | None = None,
    style_img: Image.Image | None = None,
    complex_name: str = '',
) -> dict:
    """QA View-From-Entrance against its description (and its floor-plan sketch): whatever it invents propagates.
    A complex member is also judged against its style anchor's look (style_img)."""
    style_check, style_block = _style_anchor(style_img, 'room', complex_name)
    positions = '\n'.join(
        f"  [{p.get('id', '?')}] {p.get('description', '')}" for p in named_positions or []
    )
    positions_block = (
        f"\n## NAMED POSITIONS (each visible in the stated place unless behind the camera)"
        f"\n{positions}\n"
        if positions else ''
    )
    sketch_step = (
        "5. A FLOOR-PLAN SKETCH of the same camera comes first: it is the geometry truth. Every wall,\n"
        "   opening and object must stand where the sketch draws it, at its size; ignore the sketch's\n"
        "   flat colours, lines and simplified shapes. An object on another wall, at another depth or\n"
        "   with a clearly different footprint is a geometry issue; a camera or lens that differs from\n"
        "   the sketch caps geometry_score at 6.\n"
        if sketch_img else ''
    )
    prompt = f"""You are a QA supervisor for an AI film production pipeline.

The image is the BASE-TRUTH reference "View-From-Entrance" of an empty room: the camera
stands at the entrance looking INTO the room. Every other camera view of this room is
generated from it, so any element the description does not ask for will be copied into
every view. Judge the image strictly against the description.

## DESCRIPTION
{visual_desc}
{positions_block}
## METHOD
1. List every architectural opening in the image: doors, hatches, windows, arches,
   passages, vents large enough to read as openings. Compare their COUNT, wall and
   position with the description. An opening the description does not mention is a
   high-severity architecture issue, even if it looks plausible. For every door also
   compare hinge edge, handle side and swing with the description.
2. List every piece of furniture and equipment. Each must be described or be a named
   position; anything else is an unrequested object. Each described or named element
   that is missing, duplicated, or on the wrong wall/side is an issue.
3. Check materials, colors, lighting and fixtures against the description.
4. Check the camera: at the entrance, looking into the room.
   {view_rule('View-From-Entrance')}
   The room is empty: no people, no text, no captions, no panels.
{sketch_step}
## SCORING

**style_score** (0–10): materials, colors, textures, finishes and lighting match the
  description.{style_check}

**architecture_score** (0–10): the inventory matches — same openings, same objects,
  same counts, nothing missing, nothing added. One unrequested door or window caps
  this score at 6.

**geometry_score** (0–10): camera position/direction is View-From-Entrance and every
  object sits on the described wall/side and at the described depth.

{_room_qa_output_spec(threshold)}"""
    image_content = (["# FLOOR-PLAN SKETCH (geometry truth for this camera)\n", sketch_img] if sketch_img else []) + [
        *style_block, "# VIEW TO EVALUATE: View-From-Entrance\n", view_img]
    result, api_error = _call_room_qa(llm, image_content, prompt, 'View-From-Entrance')
    return normalize_room_view_qa(result, pass_threshold=threshold, api_error=api_error)


def analyze_outdoor_description(
    llm: BaseLLM,
    view_img: Image.Image,
    visual_desc: str,
    threshold: int = ROOM_QA_PASS_THRESHOLD,
    style_img: Image.Image | None = None,
    complex_name: str = '',
    rooftop: bool = False,
    frame_block: str = '',
    ways: dict[str, str] | None = None,
    signs: list[str] | None = None,
    at: dict[str, tuple[float, float]] | None = None,
) -> dict:
    """QA View-Primary against its description: the other station views are built from it. A complex
    member is also judged against its style anchor's look (style_img). A rooftop's is an aerial of the whole roof.
    frame_block: the anchors as this camera frames them (anchor_prompt._anchor_visibility_block), the render's own:
    what it puts outside the frame or behind the lens is never asked for (Sevens.07's arena: press box and side masts
    behind the stands, out of frame, failed the view as 'missing')."""
    style_check, style_block = _style_anchor(style_img, 'location', complex_name)
    camera = ("""a high oblique aerial of a ROOFTOP: the camera stands back from and above the roof's REAR
edge and looks down about 45° across the roof toward AHEAD (the primary direction); the whole roof deck with all
its edges is in frame, the street and neighbouring roofs around. The eight edge views are built from it: what it
draws on the roof is copied into them.""" if rooftop else """the location's STATION, facing AHEAD (the primary direction). The other views turn in
place at the same spot: RIGHT, BEHIND, LEFT. Anything the image invents is copied into them.""")
    behind = ('Nothing on the roof is behind the camera: every edge of the roof must show.' if rooftop
              else 'The BEHIND section is behind the camera: never show or require it.')
    eye = ('high above and behind the rear edge, looking down onto the whole roof' if rooftop
           else 'at eye height at the station facing AHEAD')
    prompt = f"""You are a QA supervisor for an AI film production pipeline.

The image is the BASE-TRUTH reference "View-Primary" of an empty outdoor location. The camera shows
{camera}

## DESCRIPTION
{visual_desc}
{f'''
## WHAT THIS CAMERA FRAMES (the 3D layout the image was drawn from)
{frame_block}''' if frame_block else ''}
## METHOD
1. Find the AHEAD section of the description (or the primary direction): what must fill the
   view straight ahead and in the distance.
2. The RIGHT section must line the image-right edge, the LEFT section the image-left edge —
   e.g. a street's main facade the description puts on the RIGHT runs along the image-right side,
   receding. A side swapped left/right is a high-severity geometry issue.
3. {behind}
4. List buildings, openings, landmarks and street furniture in the image; each must be described.
   An unrequested landmark or a missing named one is an architecture issue.{'''
   A thing WHAT THIS CAMERA FRAMES lists outside the frustum or behind the camera is not in this
   image: its absence is no issue, whatever the description says; drawn in frame, it is one.''' if frame_block else ''}
5. Check materials, era, weather, time of day and light against the description.
   The location is empty: no people, no text, no captions, no panels.{'' if rooftop else f'''
6. LANDMARKS: people and things are placed by them. Along each built or planted side, and at the
   far end, a distinct landmark at least {LANDMARK_HEIGHT_M:g} m tall must show about every {LANDMARK_GAP_M:g} m of depth.
   A side that is one uniform facade or hedge for longer{', counting only the stretch in frame,' if frame_block else ''}, a described landmark too small or too
   alike its neighbours to tell apart, or left and right sides that look the same (a turned view
   could not be told from its mirror) is a high-severity architecture issue.'''}

## SCORING

**style_score** (0–10): materials, era, weather and light match the description.{style_check}

**architecture_score** (0–10): the inventory matches — same buildings, landmarks and street
  furniture, nothing missing, nothing added.

**geometry_score** (0–10): the camera stands {eye}, and
  every element sits on its described side and at its described distance.

{_climb_question(ways or {})}{_opening_question(at or {})}{_sign_question(signs or [])}{_room_qa_output_spec(threshold)}"""
    image_content = [*style_block, f"# VIEW TO EVALUATE: {OUTDOOR_TRUTH}\n", view_img]
    result, api_error = _call_room_qa(llm, image_content, prompt, OUTDOOR_TRUTH)
    judged = apply_climbs(normalize_room_view_qa(result, pass_threshold=threshold, api_error=api_error),
                          result.get('climbs_seen'), ways or {}, threshold)
    judged = apply_openings(judged, result.get('openings_seen'), at or {}, threshold)
    return apply_signs(judged, result.get('signs_seen'), signs or [], threshold)
