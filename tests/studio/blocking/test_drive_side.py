"""Which side a car's wheel is on, and what follows from it: seats, pictures, traffic, the 180-degree line."""
import os
import unittest
from unittest import mock

from lib.studio.geometry.blocking import room_blocking
from lib.studio.geometry.blocking.annotation import annotate
from lib.studio.geometry.blocking.blocking import basis, project
from lib.studio.geometry.blocking.car_track import Spot, car_spot
from lib.studio.geometry.blocking.street_cars import riders, scene_vehicle
from lib.studio.geometry.blocking.traffic import traffic
from lib.studio.geometry.positions.positions import Pose, spatial_conflicts
from lib.studio.geometry.vehicles import car_body, car_people, car_prompt, car_shots, seats, vehicle_geometry as vg

SALOON = {'type': 'Vehicle', 'visual_desc': 'A big pale-blue saloon.'}
CARS = {'BMW-Exterior': SALOON,
        'BMW-Interior-From-Entrance': {**SALOON, 'visual_desc': 'a saloon cabin: the right-front driver seat on the image-left'},
        'BMW-Interior-To-Entrance': SALOON, 'Fish': {'type': 'Character'}, 'Narrator': {'type': 'Character'}}
NARRATOR = {'name': 'Narrator', 'visual_ref': 'Narrator', 'vehicle_position': 'driver', 'position': '', 'gaze_target': 'Fish'}
FISH = {'name': 'Fish', 'visual_ref': 'Fish', 'vehicle_position': 'front-passenger', 'position': '', 'gaze_target': 'Narrator'}


def ride(shot, scale='MS', framed='Narrator'):
    return {'panel_index': 1, 'scale': scale, 'vehicle_shot': shot, 'location_references': ['BMW-Interior-From-Entrance'],
            'references': [framed], 'drama_requirements': {'focus_priority': {'primary_target': framed}},
            'state': {'place': 'BMW', 'actors': [{**a, 'in_frame': a['name'] == framed} for a in (NARRATOR, FISH)]}}


def blocking(panel):
    return vg.panel_blocking(panel, None, CARS.get, '16:9')


class StatedSideTests(unittest.TestCase):
    def test_a_card_field_then_its_text_then_the_environment(self):
        said = {'visual_desc': 'a right-hand driver seat'}
        self.assertEqual(car_body.drive_side([{'drive_side': 'LHD'}, said]), 'lhd')
        self.assertEqual(car_body.drive_side([SALOON, said]), 'rhd')
        self.assertEqual(car_body.drive_side([{'visual_desc': 'a left-hand drive taxi'}]), 'lhd')
        self.assertEqual(car_body.drive_side([SALOON]), 'lhd')
        with mock.patch.dict(os.environ, AI_DRIVE_SIDE='rhd'):
            self.assertEqual(car_body.drive_side([SALOON]), 'rhd')

    def test_the_pictures_right_is_not_the_cars(self):
        self.assertEqual(car_body.stated_side([{'visual_desc': 'the driver seat on the image-right, aerial in the right front wing'}]), '')

    def test_any_card_of_the_car_speaks_for_it(self):
        self.assertEqual(car_body.cabin('BMW', CARS.get), ('sedan', 'rhd'))

    def test_the_picture_side_follows_the_way_the_view_looks(self):
        for view, side, at in (('BMW-Interior-To-Entrance', 'rhd', 'right'), ('BMW-Interior-To-Entrance', 'lhd', 'left'),
                               ('BMW-Interior-From-Entrance', 'rhd', 'left'), ('BMW-Interior-From-Entrance', 'lhd', 'right')):
            self.assertIn(f"driver's seat {'are' if 'To' in view else 'is'} at image-{at}", car_body.wheel_line(view, side))
        self.assertIn('at image-left of the windscreen when its front faces', car_body.wheel_line('BMW-Exterior', 'rhd'))
        self.assertEqual(car_body.wheel_line('BMW', 'rhd'), '')


class LineTests(unittest.TestCase):
    def test_front_seat_singles_look_at_each_other_across_the_cut(self):
        """Hitchhiker S2P3/P5: over the driver's shoulder from behind, then from the dash, both looked frame-left."""
        body = car_body.BODIES['sedan']
        for side in ('lhd', 'rhd'):
            for a, b in (('driver', 'front-passenger'), ('front-passenger', 'driver')):
                over, dash = (car_shots.build_camera(s, body, side, 'MS', (16, 9), b) for s in (f'ots:{a}>{b}', f'dash-{b}'))
                away = (car_body.head_point(a, body, side)[0] - car_body.head_point(b, body, side)[0], 0.0)
                right = [sum(r * d for r, d in zip(basis(c)[1], away)) > 0 for c in (over, dash)]
                self.assertEqual(right[0], right[1], (side, a, b))

    def test_an_ms_from_the_dash_holds_the_whole_head(self):
        b = blocking(ride('dash-driver'))
        x, y, z = car_body.head_point('driver', b.body, b.side)
        self.assertGreater(project(b.camera, (x, y, z + 0.14))[1], 0)


class TwoShotTests(unittest.TestCase):
    def shot(self, scale='MS', target='Narrator', must=(), camera='', written='dash-driver'):
        panel = ride(written, scale)
        panel |= {'camera_position': camera}
        panel['drama_requirements']['focus_priority']['primary_target'] = target
        panel['state']['must_show'] = list(must)
        return blocking(panel).shot

    def test_a_shot_about_both_front_riders_holds_both(self):
        """Hitchhiker S2: every two-shot the play asked for was a single."""
        self.assertEqual(self.shot(target='Narrator and Fish in the front seats'), 'windshield-front')
        self.assertEqual(self.shot(must=['Fish']), 'windshield-front')
        self.assertEqual(self.shot('WS', 'Narrator and Fish', camera='from rear bench behind Narrator and Fish',
                                   written='pov:rear-right>driver'), 'rear-center-forward')

    def test_a_close_up_an_over_the_shoulder_and_a_single_stay(self):
        self.assertEqual(self.shot('CU', must=['Fish']), 'dash-driver')
        self.assertEqual(self.shot(must=['Fish'], written='ots:front-passenger>driver'), 'ots:front-passenger>driver')
        self.assertEqual(self.shot(), 'dash-driver')


class EdgeTests(unittest.TestCase):
    def test_whoever_sits_in_a_seat_the_edge_shows_is_drawn(self):
        """Hitchhiker S2P5: 'do not draw this person' left the passenger seat beside the driver empty."""
        b = blocking(ride('dash-driver'))
        self.assertEqual((b.hidden, b.edged), ((), ('Fish',)))
        self.assertIn('Fish — front passenger seat: at the frame-right edge, cut by the frame', car_prompt.blocking_block(b))

    def test_a_landscape_single_shows_the_neighbours_shoulder_not_an_empty_seat(self):
        for shot, framed, other in (('dash-driver', 'Narrator', 'front-passenger'), ('dash-front-passenger', 'Fish', 'driver')):
            for scale in ('MS', 'CU'):
                b = blocking(ride(shot, scale, framed))
                x, y, z = car_body.head_point(other, b.body, b.side)
                self.assertTrue(any(0.05 < project(b.camera, (x + s * 0.23, y, z - 0.3))[0] < 0.95 for s in (-1, 1)), (shot, scale))

    def test_an_edge_passenger_keeps_the_shot_a_single_on_the_next_run(self):
        panel = ride('dash-driver')
        before, text = blocking(panel), []
        for _ in range(2):
            annotate([{'location': 'BMW', 'panels': [panel]}], CARS.get, '16:9', CARS)
            text.append(repr(panel))
        fish = panel['state']['actors'][1]
        self.assertEqual((fish['in_frame'], fish['at_edge']), (True, True))
        self.assertIn('Fish', panel['references'])
        self.assertEqual(text[0], text[1])
        self.assertEqual(blocking(panel).camera, before.camera)


ROAD = {'room_m': [40, 190], 'objects': [
    {'id': 'carriageway', 'category': 'patch', 'x': 0.5, 'y': 0.5, 'width_x': 0.175, 'depth_y': 1.0},
    {'id': 'hard-shoulder', 'category': 'patch', 'x': 0.2, 'y': 0.5, 'width_x': 0.08, 'depth_y': 1.0}],
    'zones': [{'id': 'pickup-spot', 'x': 0.62, 'y': 0.1}]}
REFS = {**CARS, 'Road-View-Primary': {'type': 'Outdoor', 'anchor_points': ROAD}, 'Mini': {'type': 'Vehicle', 'visual_desc': 'A green car.'}}
SCENE = {'location': 'Road', 'environment': {'kind': 'area', 'places': ['Road', 'BMW-Exterior']}}


def walker(**extra):
    return {'name': 'Fish', 'vehicle_position': 'none', 'pose': 'standing', 'position': 'at [pickup-spot]', 'in_frame': True,
            'placement': {'anchor': 'pickup-spot', 'relation': 'at', 'target': ''}, **extra}


def at_wheel(distance, **extra):
    return {'name': 'Narrator', 'vehicle_position': 'none', 'position': 'on [carriageway], seated in the driver seat of the BMW',
            'placement': {'anchor': '', 'relation': 'behind', 'target': 'Fish', 'distance_m': distance}, **extra}


def street(*actors, position='on [carriageway], driving toward [pickup-spot]'):
    return {'panel_index': 1, 'location_references': ['Road-View-Primary'],
            'state': {'place': 'Road', 'actors': list(actors), 'props': [{'name': 'BMW-Exterior', 'position': position}]}}


class RoadTests(unittest.TestCase):
    def test_a_car_comes_from_as_far_behind_him_as_said_not_from_the_roads_middle(self):
        for distance in (150, 30):
            x, y, yaw = car_spot(street(walker(), at_wheel(distance)), ROAD, 'rhd', 'BMW')
            self.assertAlmostEqual(y, 19 + distance)
            self.assertEqual((x > 20, yaw), (True, 0.0))  # the kerb he waits at on its left

    def test_a_hard_shoulder_holds_the_car_behind_the_bike_on_it(self):
        panel = street(position='on [hard-shoulder] 7 m behind the Bike, beside [carriageway]')
        panel['state']['props'].append({'name': 'Bike', 'position': 'on [hard-shoulder]'})
        x, y, yaw = car_spot(panel, ROAD, 'rhd', 'BMW')
        self.assertAlmostEqual(x, 8.0)
        self.assertEqual(yaw, 180.0)
        self.assertLess(y, 95 - 7)

    def test_a_driver_the_text_seats_in_a_named_car_sits_in_it(self):
        """Hitchhiker S1: 'seated in the driver seat of the BMW', vehicle_position none: a chair in the road."""
        panel, single = street(walker(), at_wheel(30)), {'location': 'Road', 'environment': {'kind': 'single'}}
        self.assertEqual(scene_vehicle(single, REFS.get, panel), 'BMW')
        poses, car = riders(panel, single, REFS.get, 'Road', ROAD, {})
        self.assertIn("BMW's driver seat", poses['Narrator'].rides)
        self.assertEqual(car[0][0], 'BMW-Exterior')

    def test_who_looks_at_the_car_faces_it_and_a_shot_past_him_holds_its_riders(self):
        """Hitchhiker S4P3: 'Policeman from behind … with Narrator and Fish inside the BMW beyond him' was a side single of
        him, and the render sat Fish in the back seat."""
        officer = walker(name='Officer', gaze_target='[BMW-Exterior]', position='at [hard-shoulder]',
                         placement={'anchor': 'hard-shoulder', 'relation': 'at', 'target': ''})
        panel = street(officer, *({**a, 'in_frame': True, 'gaze_target': 'Officer'} for a in (NARRATOR, FISH)),
                       position='on [hard-shoulder] 7 m behind the Bike')
        panel |= {'scale': 'MS', 'camera_side': 'rear',
                  'camera_position': 'Officer from behind with Narrator and Fish inside the BMW beyond him',
                  'drama_requirements': {'shot_scale': 'MS', 'focus_priority': {'primary_target': 'Officer'}}}
        panel['state'] |= {'must_show': ['Narrator', 'Fish']}
        panel['state']['props'].append({'name': 'Bike', 'position': 'on [hard-shoulder]'})
        refs = {**REFS, 'Road-View-Opposite': REFS['Road-View-Primary']}
        b = room_blocking.panel_blocking(panel, SCENE, refs.get, '16:9')
        self.assertEqual(b.framed, {'Officer', 'Narrator', 'Fish'})
        self.assertLess(abs((b.poses['Officer'].facing_deg + 180) % 360 - 180), 10)  # down the road, at the car
        self.assertEqual(b.suffix, 'View-Opposite')

    def test_who_stands_at_the_front_of_the_car_stands_at_its_bumper(self):
        """Hitchhiker S5P12: 'at the front of the BMW 3.3 Li' left the policeman 9 m from its riders."""
        for said, ahead in (('at the front of the BMW 3.3 Li', 1), ('at the boot of the car', -1)):
            poses, box = self.officer(said)
            y = poses['Officer'].metres(ROAD['room_m'])[1] - box['y'] * ROAD['room_m'][1]
            self.assertAlmostEqual(y * (1 if box['yaw'] == 180 else -1), ahead * 2.75, delta=0.5, msg=said)

    def test_the_front_of_another_vehicle_or_a_car_park_is_not_the_cars(self):
        for said in ('at the front of the police motorcycle', 'at the rear of the car park', 'in front of the BMW'):
            self.assertNotIn('Officer', self.officer(said)[0], said)

    def test_metres_off_a_rider_are_measured_from_the_car(self):
        """Hitchhiker S4P1: '7 m in front of Narrator' left the policeman's motorcycle in the BMW's bonnet."""
        room = ROAD['room_m']
        for relation, metres, posture, off in (('in-front-of', 7, 'seated', (None, 7)), ('behind', 12, 'standing', (None, -12)),
                                               ('left-of', 3, 'seated', (-3, 0)), ('right-of', 3, 'standing', (3, 0))):
            officer = walker(name='Officer', position='at [hard-shoulder]', gaze_target='Narrator',
                             placement={'anchor': '', 'relation': relation, 'target': 'Narrator', 'distance_m': metres})
            panel = street(officer, {**NARRATOR, 'in_frame': True}, position='on [hard-shoulder]')
            poses, car = riders(panel, SCENE, REFS.get, 'Road', ROAD, {'Officer': Pose(0.2, 0.5, 90.0, posture, 'hard-shoulder', 'placement')})
            car_at = Spot.of_box(car[0][3], room)
            (x, y), (rx, ry) = (car_at.local(*poses[n].metres(room)) for n in ('Officer', 'Narrator'))
            self.assertAlmostEqual(y - ry, off[1], msg=relation)
            self.assertAlmostEqual(x if off[0] is None else x - rx, off[0] or 0, msg=relation)
            if posture == 'seated':
                self.assertEqual(poses['Officer'].facing_deg, car_at.yaw)

    def test_a_person_in_the_car_is_no_unknown_target(self):
        officer = walker(name='Officer', position='ahead of the car',
                         placement={'anchor': '', 'relation': 'in-front-of', 'target': 'Narrator', 'distance_m': 7})
        self.assertEqual(spatial_conflicts(street(officer, {**NARRATOR, 'in_frame': True}), ROAD), [])
        self.assertTrue(spatial_conflicts(street(officer), ROAD))

    def officer(self, said):
        officer = walker(name='Officer', position=f'at [hard-shoulder], {said}',
                         placement={'anchor': 'hard-shoulder', 'relation': 'at', 'target': ''})
        panel = street(officer, {**NARRATOR, 'in_frame': True}, position='on [hard-shoulder]')
        poses, car = riders(panel, SCENE, REFS.get, 'Road', ROAD, {'Officer': Pose(0.2, 0.9, 90.0, 'standing', 'hard-shoulder', 'placement')})
        return poses, car[0][3]

    def test_a_scene_naming_its_car_by_the_exterior_has_it(self):
        self.assertEqual(scene_vehicle(SCENE, REFS.get), 'BMW')

    def test_a_policeman_at_the_driver_window_never_takes_the_drivers_seat(self):
        """Hitchhiker S6P8: vehicle_position 'driver' put him on the driver's lap."""
        officer = walker(name='Officer', position='at [hard-shoulder], at the driver window', vehicle_position='driver')
        actors = [officer, {**NARRATOR, 'in_frame': True}]
        body, state = car_body.BODIES['sedan'], {'state': {'actors': actors}}
        occ = car_people.occupants(state, 'rhd', body)
        self.assertEqual([o.name for o in occ], ['Narrator'])
        self.assertEqual([(u.name, u.door) for u in car_people.outsiders(state, occ, body, 'rhd')], [('Officer', 'driver')])

    def test_doors_named_by_their_seat(self):
        for text, door in (('at the open driver window', 'driver'), ("by the passenger's door", 'front-passenger'),
                           ('at the rear passenger-side door', 'rear-left')):
            self.assertEqual(seats.door_named(text, 'rhd'), door, text)

    def test_other_cars_keep_to_the_same_side(self):
        panel = street()
        panel['state']['props'] = [{'name': n, 'position': 'on [carriageway], driving toward [pickup-spot]', 'state': 'moving'}
                                   for n in ('Mini', 'BMW-Exterior')]
        moving = traffic(panel, {**ROAD, 'room_m': [20, 190]}, REFS.get, {})
        self.assertEqual(len(moving), 2)
        for _, _, box, _ in moving:
            self.assertGreater(box['x'], 0.5)  # toward the near end, x rising on its left
            self.assertEqual(box['yaw'], 0.0)
