"""An outdoor place is told apart by its landmarks (street_rules.LANDMARKS): Sniper's O'Connell Street was 105 m of
one uniform facade a side with a 0.9 m barber pole for a mark, so a body, a car or a man placed by an anchor id had
nothing in the picture to stand by."""
import io
import json
import math
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from PIL import Image


from lib.core.project import Project
from lib.studio.qa import room_critic
from lib.studio.artist.ref_render import _render_single_ref
from lib.studio.artist import room_anchors
from lib.studio.casting.bible_casting import Slot, _slot_line
from lib.studio.geometry.blocking.room_blocking import Pose
from lib.studio.geometry.blocking.place_lines import landmark_clause
from lib.studio.geometry.blocking.people_lines import world_disposition
from lib.studio.geometry.rooms.street_rules import CROSSROAD, LANDMARKS, action_box_m, landmark_issues, size_issues, span_issues, station_issues
from lib.studio.geometry.rooms.room_geometry import fractional
from lib.studio.geometry.rooms.room_plan import _plan_outdoor
from lib.studio.geometry.rooms.room_sketch import build_sketch_spec
from lib.studio.geometry.render3d.shapes import room_scenes
from lib.studio.geometry.views.view_geometry import action_station, unframed_issues


def building(id_, x, y, depth=0.1, h=15.0, label=''):
    return {'id': id_, 'label': label or id_, 'x': x, 'y': y, 'width_x': 0.05, 'depth_y': depth, 'height_m': h}


def mark(id_, x, y, h=4.0, label=''):
    return {'id': id_, 'label': label or id_, 'x': x, 'y': y, 'width_x': 0.01, 'depth_y': 0.01, 'height_m': h}


# 40 x 60 m: a landmark every 12 m on each side, two rows of buildings, zones by their landmarks
GOOD = {'room_m': [40, 60], 'station': [0.5, 0.25], 'objects': [
    building('left-red-brick-bank', 0.03, 0.25, 0.2), building('left-grey-stone-hotel', 0.03, 0.75, 0.2),
    building('right-yellow-pub', 0.97, 0.25, 0.2), building('right-white-church-front', 0.97, 0.75, 0.2),
    mark('left-gas-lamp', 0.1, 0.2), mark('left-iron-pump', 0.1, 0.4, 2.2), mark('left-oak-tree', 0.1, 0.6, 9),
    mark('left-statue', 0.1, 0.8, 5), mark('right-pillar-box', 0.9, 0.2, 2.1), mark('right-tram-pole', 0.9, 0.4, 7),
    mark('right-green-awning', 0.9, 0.6, 3), mark('right-clock-post', 0.9, 0.8, 4.5),
    {'id': 'left-sidewalk-curb', 'x': 0.1, 'y': 0.5, 'width_x': 0.05, 'depth_y': 1.0, 'height_m': 0.15}],
    'zones': [{'id': 'gas-lamp-corner', 'x': 0.15, 'y': 0.2}, {'id': 'tram-pole-stop', 'x': 0.85, 'y': 0.4}]}

# the street as read: one facade row a side, a pole under a metre, open-road zones
OCONNELL = {'room_m': [46, 105], 'objects': [
    building('left-commercial-facade-row', 0.03, 0.5, 1.0), building('right-midground-corner-facade', 0.97, 0.71, 0.58),
    building('right-foreground-facade', 0.97, 0.19, 0.38),
    mark('barber-shop-striped-pole', 0.94, 0.43, 0.9), mark('far-upper-street-horizon', 0.5, 0.98, 14)],
    'zones': [{'id': 'midground-roadway-corridor', 'x': 0.5, 'y': 0.55}]}


class IssueTests(unittest.TestCase):

    def test_an_outdoor_place_is_at_most_a_block_or_an_arena(self):
        self.assertEqual([], size_issues({'room_m': [200, 180]}))
        self.assertIn('12 x 32187 m is over 200 m', size_issues({'room_m': [12, 32187]})[0])

    def test_a_street_marked_every_twelve_metres_with_zones_by_its_landmarks_passes(self):
        self.assertEqual([], landmark_issues(GOOD))

    def test_oconnell_street_reads_as_unmarked_unsplit_with_a_zone_at_nothing(self):
        issues = '\n'.join(landmark_issues(OCONNELL))
        self.assertIn('the left side has no landmark over 0-105 m', issues)
        self.assertIn('the right side has no landmark', issues)  # the pole is under 2 m: no landmark
        self.assertIn('left-commercial-facade-row runs 105 m along the left side as one object: split it', issues)
        self.assertIn('zone midground-roadway-corridor is', issues)

    def test_mirrored_sides_unsized_marks_and_zones_misnamed_are_issues(self):
        twin = json.loads(json.dumps(GOOD))
        for o in twin['objects']:
            if o['id'].startswith('right-') and o['height_m'] < 15:
                o['label'] = o['id'] = 'right-' + {'pillar-box': 'gas-lamp', 'tram-pole': 'iron-pump',
                                                   'green-awning': 'oak-tree', 'clock-post': 'statue'}[o['id'][6:]]
        self.assertIn('the left and right sides have the same landmarks', '\n'.join(landmark_issues(twin)))
        bare = json.loads(json.dumps(GOOD))
        del bare['objects'][4]['height_m']
        bare['zones'][1]['id'] = 'bus-stop'
        issues = '\n'.join(landmark_issues(bare))
        self.assertIn('give height_m for left-gas-lamp', issues)
        self.assertIn('zone bus-stop lies by [right-tram-pole]: name it after it', issues)

    def test_open_ground_with_nothing_built_skips_the_sides(self):
        field = {'room_m': [60, 140], 'objects': [mark('boulder', 0.55, 0.31, 2.5)],
                 'zones': [{'id': 'boulder-focus', 'x': 0.55, 'y': 0.31}]}
        self.assertEqual([], landmark_issues(field))
        self.assertEqual([], landmark_issues({'objects': []}))  # no box: nothing to measure

    def test_footprints_in_metres_are_one_unit_issue_not_kilometre_rows(self):
        arena = json.loads(json.dumps(GOOD))
        arena['objects'][0].update(width_x=10, depth_y=50)  # the Gladiatorials stands, 50 m read as 50 boxes
        self.assertEqual([f"width_x and depth_y are fractions of room_m ({arena['room_m'][0]:g} x "
                          f"{arena['room_m'][1]:g} m), not metres: rescale {arena['objects'][0]['id']} and every "
                          "other footprint given in metres"], landmark_issues(arena))

    def test_a_shore_read_in_metres_is_rescaled_not_a_bush_over_the_whole_field(self):
        """Dopusk's Shore-Field: every footprint in metres, a 2 m bush clamped to the 60 x 140 m field hid Dzhoshua."""
        shore = {'room_m': [60, 140], 'objects': [
            {'id': 'low-bush', 'x': 0.25, 'y': 0.55, 'width_x': 2, 'depth_y': 2, 'category': 'hedge'},
            {'id': 'pot', 'x': 0.3, 'y': 0.5, 'width_x': 0.5, 'depth_y': 0.5},
            {'id': 'road', 'x': 0.78, 'y': 0.55, 'width_x': 6, 'depth_y': 120}]}
        objects = {o['id']: o for o in fractional(shore)['objects']}
        self.assertEqual((2 / 60, 2 / 140), (objects['low-bush']['width_x'], objects['low-bush']['depth_y']))
        self.assertEqual((0.5 / 60, 0.5 / 140), (objects['pot']['width_x'], objects['pot']['depth_y']))
        self.assertFalse(any('not metres' in i for i in landmark_issues(fractional(shore))))
        bush = next(o for o in build_sketch_spec(shore, ['Shore-View-Primary'], {}, outdoor=True)['objects']
                    if o['id'] == 'low-bush')
        self.assertAlmostEqual(2.0, bush['size_m'][0])
        self.assertEqual(GOOD, fractional(GOOD))  # fractions already: untouched

    def test_one_object_in_metres_among_fractions_alone_is_rescaled(self):
        mixed = json.loads(json.dumps(GOOD))
        mixed['objects'][0].update(width_x=2, depth_y=3)
        out = fractional(mixed)['objects']
        self.assertEqual((2 / mixed['room_m'][0], 3 / mixed['room_m'][1]), (out[0]['width_x'], out[0]['depth_y']))
        self.assertEqual(mixed['objects'][1:], out[1:])

    def test_fractional_ignores_bad_box_and_preserves_invalid_dimensions(self):
        for bad_box in ([True, 10], [float('nan'), 10], [float('inf'), 10], ['10', 10], [0, 10]):
            doc = {'room_m': bad_box, 'objects': [{'id': 'x', 'width_x': 2, 'depth_y': 3}]}
            self.assertIs(doc, fractional(doc))
        doc = {'room_m': [10, 20], 'objects': [
            {'id': 'bad-axis', 'width_x': 2, 'depth_y': 'oops'},
            {'id': 'flags', 'width_x': True, 'depth_y': float('nan')},
            {'id': 'inf-obj', 'width_x': float('inf'), 'depth_y': 0.5},
            {'id': 'neg', 'width_x': 2, 'depth_y': -1},
            {'id': 'frac', 'width_x': 0.4, 'depth_y': 0.4},
        ]}
        out = {o['id']: o for o in fractional(doc)['objects']}
        self.assertEqual((0.2, 'oops'), (out['bad-axis']['width_x'], out['bad-axis']['depth_y']))
        self.assertIs(True, out['flags']['width_x'])
        self.assertTrue(math.isnan(out['flags']['depth_y']))
        self.assertEqual(float('inf'), out['inf-obj']['width_x'])
        self.assertEqual(0.5, out['inf-obj']['depth_y'])
        self.assertEqual((0.2, -1), (out['neg']['width_x'], out['neg']['depth_y']))
        self.assertEqual((0.4, 0.4), (out['frac']['width_x'], out['frac']['depth_y']))

    def test_fractional_tie_does_not_rescale_sub_unit_object(self):
        tie = {'room_m': [10, 20], 'objects': [
            {'id': 'metric', 'width_x': 2, 'depth_y': 2},
            {'id': 'frac', 'width_x': 0.5, 'depth_y': 0.5},
        ]}
        out = {o['id']: o for o in fractional(tie)['objects']}
        self.assertEqual((0.2, 0.1), (out['metric']['width_x'], out['metric']['depth_y']))
        self.assertEqual((0.5, 0.5), (out['frac']['width_x'], out['frac']['depth_y']))


class BlockTests(unittest.TestCase):

    def blocking(self, suffix='View-Primary'):
        pose = Pose(0.85, 0.45, 180.0, 'standing', 'tram-pole-stop', 'anchor')
        return SimpleNamespace(suffix=suffix, anchors=GOOD, room_m=(40.0, 60.0), poses={'Max': pose})

    def test_outdoors_a_spot_is_told_by_its_nearest_landmark(self):
        b = self.blocking()
        self.assertEqual(', 3 m from [right-tram-pole]', landmark_clause(b, 34.0, 27.0, 'tram-pole-stop'))
        self.assertEqual(', by [right-tram-pole]', landmark_clause(b, 36.0, 24.2))
        self.assertEqual('', landmark_clause(b, 36.0, 24.0, 'right-tram-pole'))  # it stands at the landmark itself
        self.assertEqual('', landmark_clause(self.blocking('View-From-Entrance'), 34.0, 27.0))  # a room: furniture

    def test_the_disposition_names_the_landmark(self):
        line = world_disposition(self.blocking(), [{'name': 'Max', 'in_frame': True}])
        self.assertIn('Max standing at [tram-pole-stop], 3 m from [right-tram-pole]', line)


def png():
    buf = io.BytesIO()
    Image.new('RGB', (32, 32), (90, 90, 90)).save(buf, format='PNG')
    return buf.getvalue()


class PromptTests(unittest.TestCase):

    class LLM:
        def __init__(self, anchors=()):
            self.renders, self.prompts, self.anchors = [], [], list(anchors)

        def make_image(self, prompt, refs=None, **kwargs):
            self.renders.append(prompt)
            return png()

        def analyze_image(self, image, prompt, schema=None):
            self.prompts.append(prompt)
            return self.anchors.pop(0) if self.anchors else {
                'style_score': 10, 'architecture_score': 10, 'geometry_score': 10, 'issues': [],
                'regeneration_prompt': '', 'edit_instructions': [], 'edit_prompt': ''}

        def make_json(self, prompt, schema=None):
            return self.analyze_image(None, prompt, schema)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Project()
        self.project.ref_dir = Path(tmp.name)

    def render(self, view, **extra):
        llm = self.LLM()
        _render_single_ref({'name': f'Elm-Street-{view}', 'type': 'Outdoor', 'visual_desc': 'A street.', **extra},
                           {}, self.project, llm, force=True)
        return llm.renders[0]

    def test_casting_and_the_truth_render_ask_for_landmarks_derived_views_do_not(self):
        street = {'key': 'elm', 'type': 'Outdoor', 'ref_name': 'Elm-Street'}
        primary = _slot_line(street, Slot('elm', '', 'View-Primary', 'Elm-Street-View-Primary'))
        self.assertIn(LANDMARKS, primary)
        self.assertIn(CROSSROAD, primary)
        self.assertNotIn(LANDMARKS, _slot_line(street, Slot('elm', '', 'View-Opposite', 'Elm-Street-View-Opposite')))
        self.assertIn(LANDMARKS, self.render('View-Primary'))
        self.assertNotIn(LANDMARKS, self.render('View-Opposite'))  # it copies the truth view: never invents marks
        self.assertNotIn(LANDMARKS, self.render('View-Primary', ground=False))  # open water: nothing to mark

    def test_the_truth_qa_checks_landmarks_except_on_a_roof(self):
        image = Image.new('RGB', (8, 8))
        for roof in (False, True):
            llm = self.LLM()
            room_critic.analyze_outdoor_description(llm, image, 'A street.', rooftop=roof)
            self.assertEqual(not roof, 'LANDMARKS: people and things are placed by them' in llm.prompts[0])

    def test_the_truth_qa_never_asks_for_what_its_camera_does_not_frame(self):
        """Sevens.07's arena failed as 'missing' its press box and side masts, behind the stands out of frame."""
        image, frame = Image.new('RGB', (8, 8)), 'OBJECTS OUTSIDE THIS CAMERA FRUSTUM:\n  - press-box'
        llm = self.LLM()
        room_critic.analyze_outdoor_description(llm, image, 'A street.', frame_block=frame)
        self.assertIn(frame, llm.prompts[0])
        self.assertIn('its absence is no issue', llm.prompts[0])
        llm = self.LLM()
        room_critic.analyze_outdoor_description(llm, image, 'A street.')
        self.assertNotIn('WHAT THIS CAMERA FRAMES', llm.prompts[0])

    def test_anchors_short_of_landmarks_are_read_again_then_saved_with_their_issues(self):
        name = 'Elm-Street-View-Primary'
        (self.project.ref_dir / 'elm-street-view-primary.json').write_text(
            json.dumps({'name': name, 'type': 'Outdoor', 'visual_desc': 'A street.'}))
        bare, fixed = json.loads(json.dumps(OCONNELL)), GOOD
        for answers, issues in (([bare, fixed], False), ([bare, bare], True)):
            llm = self.LLM(answers)
            with mock.patch.object(room_anchors, 'load_character_refs'), \
                    mock.patch('lib.studio.artist.room_anchors.classify_anchor_shapes', side_effect=lambda a, *_, **__: a):
                self.project.character_info = {name: {'name': name, 'type': 'Outdoor', 'visual_desc': 'A street.'}}
                self.project.character_images = {}
                with self.assertLogs('lib.studio.artist.room_anchors', level='INFO'):
                    room_anchors.run_room_anchors(self.project, llm)
            saved = json.loads((self.project.ref_dir / 'elm-street-view-primary.json').read_text())
            self.assertEqual(2, len(llm.prompts))
            self.assertIn('THEY FAILED THESE CHECKS', llm.prompts[1])
            self.assertEqual(issues, bool(saved.get('landmark_issues')), saved.get('landmark_issues'))
            self.assertEqual((bare if issues else fixed)['room_m'], saved['anchor_points']['room_m'])


class StationTests(unittest.TestCase):
    def test_a_station_right_before_a_tombstone_is_moved(self):
        def anchors(y, **over):
            return {'room_m': [35, 45], 'station': [0.5, 0.844], 'objects': [
                {'id': 'grey-tombstone', 'x': 0.5, 'y': y, 'width_x': 0.03, 'depth_y': 0.01, 'height_m': 1.4, **over}]}
        self.assertIn('grey-tombstone (0.9 m)', station_issues(anchors(0.87))[0])
        self.assertEqual([], station_issues(anchors(0.93)))  # 3.6 m ahead
        self.assertEqual([], station_issues(anchors(0.8)))  # behind it
        self.assertEqual([], station_issues(anchors(0.87, x=0.7)))
        self.assertEqual([], station_issues(anchors(0.87, height_m=0.5)))
        self.assertEqual([], station_issues({'objects': []}))


def rock(id_, x, y, width=5.0, depth=3.0, room=(40, 45)):
    return {'id': id_, 'x': x / room[0], 'y': y / room[1], 'width_x': width / room[0], 'depth_y': depth / room[1], 'height_m': 2.2}


def camp(near=18.0, room=(40, 45), **over):
    """Cowboys at their fire, their rocks beside it, the action starting `near` metres in."""
    return {'room_m': list(room), 'station': [0.5, 0.9], 'objects': [
        rock('cowboys-rocks', 10, near + 1.5, room=room), rock('canyon-wall', 7, 20, 2, 40, room), rock('far-boulders', 22, 43, 6, 3, room)],
        'zones': [{'id': 'rocks-zone', 'x': 10 / room[0], 'y': (near + 4) / room[1]},
                  {'id': 'fire-zone', 'x': 18 / room[0], 'y': (near + 6) / room[1]}], **over}


class ActionTests(unittest.TestCase):
    def test_the_box_holds_the_spots_and_the_cover_beside_them(self):
        self.assertEqual([7.5, 18.0, 18.0, 24.0], [round(v, 2) for v in action_box_m(camp())])  # not the wall beside them, no far rock
        self.assertIsNone(action_box_m({**camp(), 'zones': []}))

    def test_the_station_stands_back_until_all_of_it_is_in_the_lens(self):
        plan = camp()
        self.assertIn('rocks-zone, fire-zone', unframed_issues(plan)[0])  # the camera is past them
        plan['station'] = action_station(plan)
        x, y = plan['station'][0] * 40, plan['station'][1] * 45
        self.assertAlmostEqual(12.75, x, 1)
        self.assertGreater((18 - y) * 0.637, 18 - x)  # the near corners of the box
        self.assertEqual([], unframed_issues(plan))

    def test_a_shore_is_seen_from_its_waterline_with_room_for_a_boat(self):
        def sheet(**kw):
            return {'id': 'strait-water', 'label': 'open water', 'x': 0.1, 'y': 0.5, 'width_x': 0.3, 'depth_y': 1.0, 'height_m': 0.1, **kw}
        x = action_station(camp())[0]
        for side, shift in ((sheet(x=0.05), -1), (sheet(x=0.6), 1), (sheet(x=0.05, width_x=0.05), 0), (sheet(x=0.05, height_m=3), 0)):
            shore = camp()
            shore['objects'].append(side)
            moved = action_station(shore)[0] - x
            self.assertEqual((moved > 0) - (moved < 0), shift, side)
            self.assertLessEqual(abs(moved) * 40, 2.6)

    def test_open_water_is_drawn_in_another_colour_than_its_shore(self):
        shore = camp()
        shore['objects'] = [{'id': i, 'label': i, 'category': 'patch', 'x': x, 'y': 0.5, 'width_x': 0.4, 'depth_y': 1.0, 'height_m': 0.1}
                            for i, x in (('pebble-beach', 0.7), ('strait-water', 0.3))]
        scene, = room_scenes(build_sketch_spec(shore, ['Camp-View-Primary'], {}, outdoor=True))
        beach, water = ({tuple(m.color) for m in scene.meshes if m.group == i} for i in ('pebble-beach', 'strait-water'))
        self.assertTrue(beach and water)
        self.assertFalse(beach & water)

    def test_an_action_at_the_near_end_is_asked_to_leave_the_camera_room(self):
        plan = camp(near=2.0)
        plan['zones'].append({'id': 'mouth-zone', 'x': 0.9, 'y': 0.05})
        plan['station'] = action_station(plan)
        self.assertEqual(0.0, plan['station'][1])
        self.assertRegex(unframed_issues(plan)[0], '0 m from the near end, does not show .*mouth-zone')

    def test_a_raised_floor_keeps_its_own_station(self):
        ledge = camp(station_level_m=30)
        self.assertIsNone(action_station(ledge))
        self.assertEqual([], unframed_issues(ledge))

    def test_two_groups_a_canyon_apart_are_two_places(self):
        self.assertEqual([], span_issues(camp()))
        long = camp(room=(40, 100))
        long['zones'].append({'id': 'boulders-zone', 'x': 0.55, 'y': 0.75})
        self.assertIn('a place each', span_issues(long)[0])

    def test_a_plan_takes_its_station_from_its_action_and_its_text_says_so(self):
        name, desc = 'Camp-View-Primary', ('LOCATION TYPE: canyon.\nSTATION: 25 m from the near end.\nGROUND: dust.\n'
                                           'Behind the camera, not visible: `cowboys-rocks`, `fire-zone`, `canyon-mouth`.')
        plan = camp()
        plan['objects'].append(rock('canyon-mouth', 20, 0, 40, 1))
        info = {'name': name, 'type': 'Outdoor', 'visual_desc': desc}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'camp-view-primary.json'
            path.write_text(json.dumps(info))
            project = mock.Mock(ref_dir=Path(tmp), character_info={name: info})
            with mock.patch('lib.studio.geometry.rooms.room_plan._generate_outdoor_anchors', return_value=plan):
                _plan_outdoor(project, None, name, info, 1)
            saved = json.loads(path.read_text())
        self.assertEqual(action_station(camp()), saved['anchor_points']['station'])
        self.assertIn('STATION: the camera stands 5 m from the near end and 13 m from the left side', saved['visual_desc'])
        self.assertTrue(saved['visual_desc'].endswith('left side, eye height, facing AHEAD.\nGROUND: dust.\nBehind the camera, not visible: `canyon-mouth`.'))
