"""People riding in the open bed of a pickup or a truck, its driver in the cab."""
import copy
import unittest

from lib.studio.geometry.blocking.blocking_sketch import block_text, panel_blocking
from lib.studio.geometry.blocking.resting_spots import carried_box
from lib.studio.geometry.blocking.street_cars import _BED_LABELS
from lib.studio.geometry.rooms.room_models import open_bed
from lib.studio.geometry.vehicles.car_body import BODIES
from lib.studio.geometry.vehicles.car_drivers import seat_driver, seated_riders
from lib.studio.geometry.vehicles.seats import vehicle_kind
from tests.studio.blocking.test_car_street import AT_TABLES, REFS, SCENE

PICKUP, TRUCK, TAXI = 'A crew-cab pickup truck.', 'A cargo truck with an open wooden body.', 'A yellow sedan taxi.'


def refs(vehicle):
    return {**REFS, 'Taksi-Exterior': {'name': 'Taksi-Exterior', 'type': 'Vehicle', 'visual_desc': vehicle},
            **{n: {'name': n, 'type': 'Character'} for n in ('Driver', 'Hunter', 'Scout')}}


def rider(name, position, seat='cargo', pose='standing'):
    return {'name': name, 'visual_ref': name, 'vehicle_position': seat, 'in_frame': True, 'position': position, 'pose': pose, 'placement': AT_TABLES}


def blocking(vehicle, *actors):
    panel = {'panel_index': 1, 'scale': 'WS', 'camera_position': 'Cafe-View-Ortho-Primary, from the roadway alongside the Taksi',
             'location_references': ['Taksi-Interior-From-Entrance'], 'references': ['Hunter'],
             'drama_requirements': {'shot_scale': 'WS', 'focus_priority': {'primary_target': 'Hunter'}},
             'state': {'place': 'Taksi', 'must_show': ['Hunter'],
                       'actors': [rider('Driver', "in the driver's seat", 'driver', 'seated'), *copy.deepcopy(actors)]}}
    return panel_blocking(panel, SCENE, refs(vehicle).get, '16:9')


class OpenBedTests(unittest.TestCase):
    def test_the_hunter_stands_on_the_bed_behind_the_driver_in_the_cab(self):
        for vehicle, floor in ((PICKUP, 0.91), (TRUCK, 1.31)):
            for seat in ('cargo', 'none'):
                b = blocking(vehicle, rider('Hunter', 'standing in the back of Taksi', seat))
                hunter, driver = b.poses['Hunter'], b.poses['Driver']
                self.assertEqual((hunter.posture, hunter.floor_m), ('standing', floor))
                self.assertLess(hunter.y, driver.y)  # the car drives up y
                text = block_text(b)
                self.assertIn("standing in Taksi's open bed, behind its cab", text)
                self.assertIn('Hunter in the bed, outside the cab', text)
                self.assertIn('Driver inside the cab', text)

    def test_two_ride_abreast_and_one_at_the_tailgate_behind_them(self):
        b = blocking(TRUCK, rider('Hunter', 'in the truck bed of Taksi'), rider('Scout', 'at the tailgate, in the truck bed of Taksi'))
        self.assertGreater((b.poses['Hunter'].y - b.poses['Scout'].y) * b.room_m[1], 2)
        b = blocking(TRUCK, rider('Hunter', 'in the truck bed of Taksi'), rider('Scout', 'in the truck bed of Taksi'))
        self.assertAlmostEqual(abs(b.poses['Hunter'].x - b.poses['Scout'].x) * b.room_m[0], 0.8)

    def test_a_car_without_a_bed_carries_nobody_in_it(self):
        text = block_text(blocking(TAXI, rider('Hunter', 'standing beside [cafe-tables]', 'none')))
        self.assertNotIn('open bed', text)
        self.assertNotIn('Its one size', text)

    def test_nobody_in_an_open_bed_is_moved_into_the_cab(self):
        state = [{'name': 'Hunter', 'vehicle_position': 'cargo'}]
        self.assertEqual(seated_riders(copy.deepcopy(state), refs(PICKUP), '', 'Taksi'), [])
        self.assertEqual(seated_riders(copy.deepcopy(state), refs(TAXI), '', 'Taksi'), ['Hunter'])

    def test_a_truck_with_people_only_in_its_bed_has_a_driver(self):
        for vehicle, seated in ((PICKUP, True), (TAXI, False)):
            panel = {'location_references': ['Taksi-Interior-From-Entrance'], 'state': {'place': 'Taksi', 'actors': [rider('Hunter', 'in the truck bed')]}}
            self.assertEqual(seat_driver(panel, {'location': 'Taksi'}, refs(vehicle)), seated)

    def test_its_sketch_box_is_its_body(self):
        for key, words in _BED_LABELS.items():
            body, label = BODIES[key], f'X {words}vehicle'
            self.assertEqual(open_bed(label)[1], body.trunk_len)
            self.assertAlmostEqual(open_bed(label)[0], 0.66 + body.floor_h)
            self.assertAlmostEqual(carried_box(label)[1], body.dash_y + body.hood_len - body.rear_wall_y + body.trunk_len)

    def test_which_trucks_have_an_open_bed(self):
        for text, kind in (('a flatbed truck', 'flatbed'), ('an army truck', 'flatbed'), (TRUCK, 'flatbed'), ('a refrigerated truck', 'truck')):
            self.assertEqual(vehicle_kind(text), kind, text)
