"""AI_POSITION_FIELDS=1: Pass 1A fills where a person is as fields, and code writes the `position` sentence from them."""
import copy
import os
import re

from lib.core.schemas import PASS1A_SCHEMA

_SIDES = {'on the left of': 'left', 'on the right of': 'right'}  # said as NEAR_SIDE asks: that person's own side
_SPOT = {
    'type': 'object',
    'description': "Where they are as the panel opens, after the last panel's move. Code writes `position` from it.",
    'properties': {
        'anchor': {'type': 'string', 'description': "The ONE zone they are at, or, where no zone is near, the object: its ROOM ANCHOR id, no brackets. '' only in a vehicle's seat."},
        'object': {'type': 'string', 'description': "The object there they are behind, on or against, by its ROOM ANCHOR id, no brackets; '' for none. A zone is no object."},
        'object_relation': {'type': 'string', 'enum': ['', 'on', 'behind', 'in front of', 'against', 'beside', 'against the wall by'],
                            'description': "How they stand to that object; `against the wall by` is back to the room's wall, on its free stretch beside the object; '' without one."},
        'object_distance_m': {'type': 'number', 'description': "Metres still between them and that object, on the way to it: 5 `in front of` rocks they crawl to; 0 at it, or without one."},
        'person': {'type': 'string', 'description': "Someone at the same anchor they are placed by, by name; '' for nobody, or for anyone elsewhere. Of two people one is placed by the other, never each by the other."},
        'person_relation': {'type': 'string', 'enum': ['', 'in front of', 'behind', *_SIDES, 'in the saddle of'],
                            'description': "How they stand to that person, by the way THAT person faces: `behind` is at their back, `on the left of` at their own left hand. '' without one."},
        'distance_m': {'type': 'number', 'description': 'Metres from that person; 0 without one, or when unsaid.'},
        'detail': {'type': 'string', 'description': "Only what the fields cannot say: 'at its far end', 'right leg pinned under the pony'. No other place, side or distance, no field said again. '' for none."},
    },
    'required': ['anchor', 'object', 'object_relation', 'object_distance_m', 'person', 'person_relation', 'distance_m', 'detail'], 'additionalProperties': False}
RULE = ("POSITION FIELDS: this answer has `spot` in place of `position`. Every rule above on `position` holds for what its "
        "fields say together; no sentence is written.")


def enabled() -> bool:
    return os.getenv('AI_POSITION_FIELDS', '').strip() == '1'


def schema() -> dict:
    """PASS1A_SCHEMA, its actors' `position` replaced by `spot` when the switch is on."""
    if not enabled():
        return PASS1A_SCHEMA
    out = copy.deepcopy(PASS1A_SCHEMA)
    actor = out['properties']['panels']['items']['properties']['state']['properties']['actors']['items']
    actor['properties'] = {'spot' if k == 'position' else k: _SPOT if k == 'position' else v for k, v in actor['properties'].items()}
    actor['required'] = ['spot' if k == 'position' else k for k in actor['required']]
    return out


def _id(text: str | None) -> str:
    return (text or '').strip('[] ')


def sentence(spot: dict) -> str:
    """'at [firing-gap], behind [ledge-rocks], 0.4 m behind Ned'; a side is 'on Ned's left, 0.8 m from Ned'."""
    anchor, thing, person, by = _id(spot.get('anchor')), _id(spot.get('object')), spot.get('person'), spot.get('person_relation')
    metres, short = (f'{m:g} m ' if (m := spot.get(k)) else '' for k in ('distance_m', 'object_distance_m'))
    detail = (spot.get('detail') or '').strip()
    if person and by:  # the relation said again, and 'beside' where the field has the side
        detail = re.sub(rf'^(?:[\d.]+ ?m )?(?:directly |close )?(?:{by}|beside) {re.escape(person)}\b(?![\'’]s)[, ]*', '', detail)
    return ', '.join(filter(None, (
        anchor and anchor != thing and f'at [{anchor}]',
        thing and f"{short}{spot.get('object_relation') or 'at'} [{thing}]",
        person and by in _SIDES and f"on {person}'s {_SIDES[by]}",
        person and by and by not in _SIDES and f'{metres}{by} {person}',
        person and metres and (not by or by in _SIDES) and f'{metres}from {person}',
        detail)))


def write_positions(p1a: dict | None) -> None:
    """Each actor's `spot` as `position`. A distance from someone at another anchor goes: the two spots say it."""
    for panel in (p1a or {}).get('panels', []):
        actors = (panel.get('state') or {}).get('actors') or []
        at = {a.get('name'): _id(a['spot'].get('anchor')) for a in actors if a.get('spot')}
        for actor in actors:
            if spot := actor.pop('spot', None):
                apart = at.get(spot.get('person'), at[actor.get('name')]) != at[actor.get('name')]
                actor['position'] = sentence({**spot, 'distance_m': 0} if apart else spot)
