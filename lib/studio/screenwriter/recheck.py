"""The checks of a finished screenplay that need neither its plan nor the source: a panel edited by hand passes none of the
screenwriter's own."""
from lib.studio.continuity.ledger import Issue
from lib.studio.qa import panel_lint as lint
from lib.studio.screenwriter import cast, patcher


def _posture(actor: dict) -> str | None:
    return (actor.get('pos') or actor.get('placement') or {}).get('posture')


def scene_issues(story: list[dict], i: int, refs: dict[str, dict], aspect: str) -> list[Issue]:
    """What the passes' lints, the solved positions and cameras and the ledger find in scene `i`, the scene's own
    first, then in panel order."""
    scene = story[i]
    sid, panels = scene.get('scene_id'), scene.get('panels', [])
    people = {a['name'] for p in panels for a in (p.get('state') or {}).get('actors') or [] if a.get('name')}

    def person(name: str) -> str | None:
        return cast.person(name, refs)

    found = (
        patcher.solve(story, i, refs.get, aspect, refs).issues
        + lint.architecture_issues(scene, sid) + lint.scale_issues(scene, sid) + lint.lens_issues(panels, sid)
        + lint.state_issues(scene, sid) + lint.place_issues(scene, scene, sid) + lint.unshown_issues(panels, scene, sid)
        + lint.look_issues(scene, sid, {n: r['variations'] for n, r in refs.items() if r.get('variations')})
        + lint.hit_issues(scene, sid, refs) + lint.call_issues(scene, sid)
        + lint.crossing_issues(scene, scene, scene, sid, refs.get)
        + lint.switched_hand_issues(scene, sid) + lint.hidden_part_issues(scene, sid, refs) + lint.vehicle_issues(scene, sid, refs.get)
        + lint.gang_issues(scene, sid, lambda name: cast.split_gang(name, refs))
        + lint.move_issues(panels, sid, longest=True) + lint.landed_issues(panels, sid, _posture)
        + lint.ended_issues(panels, sid, _posture) + lint.fall_issues(panels, sid, _posture)
        + lint.packed_fall_issues(scene, sid) + lint.impact_issues(scene, scene, sid)
        + lint.visual_issues(scene, scene, sid) + lint.contact_notes(scene, scene, sid)
        + lint.motion_issues(scene, sid, scene, scene, scene) + lint.listener_issues(scene, sid, people, person)
        + lint.sound_issues(scene, scene, sid) + lint.reveal_issues(scene, sid, person))
    return sorted(dict.fromkeys(x for x in found if x.scene_id == sid),
                  key=lambda x: x.panel_index if isinstance(x.panel_index, int) else 0)
