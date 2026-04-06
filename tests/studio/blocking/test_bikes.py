"""A two-wheeler is under its rider, beside whom it fell by, over the leg it pins, before whom it covers."""
import math
import unittest

from lib.studio.geometry.blocking.people_lines import _stance
from lib.studio.geometry.blocking.resting_spots import carried_label, placed_bikes
from lib.studio.geometry.blocking.room_blocking import panel_blocking
from lib.studio.geometry.blocking.sketch_specs import sketch_spec
from lib.studio.geometry.positions.positions import resolve
from lib.studio.geometry.render3d import shapes
from lib.studio.geometry.rooms.room_models import BIKES_M, bike_kind, classify_object
from lib.studio.geometry.rooms.room_sketch import build_sketch_spec
from tests.support import placement_actor as actor, placement_panel as panel

BIKE = 'Old-Motorcycle-Exterior'
ROAD = {'room_m': [40, 60], 'room_height_m': 12, 'station': [0.5, 0.1], 'objects': [
    {'id': 'dirt-road', 'x': 0.5, 'y': 0.5, 'width_x': 0.3, 'depth_y': 0.9, 'height_m': 0.05}],
    'zones': [{'id': 'bend-spot', 'x': 0.5, 'y': 0.9}]}
REFS = {f'Road-{v}': {'type': 'Outdoor', **({'anchor_points': ROAD} if v == 'View-Primary' else {})}
        for v in ('View-Primary', 'View-Opposite', 'View-Ortho-Primary', 'View-Ortho-Opposite')}


def shot(*actors, bike='resting on [dirt-road]', scale='WS'):
    p = panel(*actors, ref='Road-View-Primary', scale=scale)
    p['state']['props'] = [{'name': BIKE, 'position': bike, 'state': 'resting'}]
    return p


def rider(position='at [dirt-road], seated astride the Old-Motorcycle-Exterior', pose='', posture='seated'):
    return actor('Joe', 'dirt-road', gaze='bend-spot', posture=posture, position=position, pose=pose)


def blocked(p):
    return panel_blocking(p, {'location': 'Road-View-Primary'}, REFS.get, '16:9')


class RiddenTests(unittest.TestCase):
    def test_a_rider_sits_on_the_motorcycle_no_chair(self):
        b = blocked(shot(rider()))
        joe = b.poses['Joe']
        self.assertEqual((joe.mount, joe.posture), (BIKE, 'seated'))
        self.assertIn('handlebars', _stance(joe))
        spec = sketch_spec(b)
        self.assertEqual([o['category'] for o in spec['objects'] if o['id'] != 'dirt-road'], ['motorcycle'])
        self.assertIn('bike-joe', {m.group for m in shapes.room_scenes(spec)[0].meshes})  # not struck with the lens' space

    def test_a_rider_at_the_spot_they_rode_to_keeps_their_way(self):
        """Dopusk S3P2: at the bend, chest 'toward' the bend, eyes on the shoulder behind: the bike turned round."""
        start = {**shot(rider()), 'panel_index': 1}
        there = {**shot({**rider('at [bend-spot], seated astride the Old-Motorcycle-Exterior'), 'gaze_target': 'dirt-road',
                         'chest_direction': 'toward bend-spot',
                         'placement': {'anchor': 'bend-spot', 'relation': 'at', 'posture': 'seated'}}), 'panel_index': 2,
                 'location_references': ['Road-View-Opposite']}
        scene = {'location': 'Road-View-Primary', 'panels': [start, there]}

        def heading(p):
            return panel_blocking(p, scene, REFS.get, '16:9').poses['Joe'].axis_deg
        self.assertAlmostEqual(heading(there), 180, delta=1)
        away = {**shot(actor('Ann', 'desk'), scale='MS'), 'panel_index': 1.5, 'location_references': ['Office-View-From-Entrance']}
        scene['panels'].insert(1, away)  # a cutaway between
        self.assertAlmostEqual(heading(there), 180, delta=1)
        there['state']['time_cut'] = True
        self.assertAlmostEqual(heading(there) % 360, 0, delta=1)  # another ride: the eyes alone turn him

    def test_beside_or_walking_to_a_motorcycle_is_no_rider(self):
        for text, posture in (('seated beside the fallen motorcycle', 'seated'), ('walking to the motorcycle', 'standing'),
                              ('standing astride the motorcycle', 'standing')):
            self.assertEqual(resolve(shot(rider(text, posture=posture)), ROAD)['Joe'].mount, '', text)

    def test_the_make_alone_names_the_bike(self):
        """Dopusk S4P1: 'astride the Suzuki', the prop suzuki-motorcycle, was drawn on a chair."""
        def mount(text, prop='suzuki-motorcycle'):
            p = shot(rider(f'at [dirt-road], {text}'))
            p['state']['props'] = [{'name': prop, 'position': 'on [dirt-road]', 'state': 'moving'}]
            joe = resolve(p, ROAD)['Joe']
            return joe.mount, joe.bike
        self.assertEqual(mount('seated astride the Suzuki with both hands on the handlebars'), ('suzuki-motorcycle', 'motorcycle'))
        for text, prop in (('seated beside the Suzuki', 'suzuki-motorcycle'), ('seated on the old crate', 'Old-Motorcycle'),
                           ('seated on Kaito', 'suzuki-motorcycle')):
            self.assertEqual(mount(text, prop), ('', ''), text)

    def test_a_motorcycle_is_no_car(self):
        self.assertEqual(classify_object({'id': 'old-motorcycle'}), 'motorcycle')
        self.assertEqual(classify_object({'id': 'old-truck'}), 'vehicle')

    def test_each_kind_carries_its_rider_at_its_own_height(self):
        for text, posture, kind in (('riding his bicycle', 'seated', 'bicycle'), ('seated on the moped', 'seated', 'motorcycle'),
                                    ('standing on her scooter', 'standing', 'kick_scooter'),
                                    ('riding an electric scooter', 'standing', 'kick_scooter'),
                                    ('seated on the scooter', 'seated', 'motorcycle')):
            p = shot(rider(f'at [dirt-road], {text}', posture=posture))
            p['state']['props'] = []
            b = blocked(p)
            joe = b.poses['Joe']
            self.assertEqual((joe.bike, joe.posture), (kind, posture), text)
            self.assertAlmostEqual(joe.floor_m + 0.45 * (posture == 'seated'), BIKES_M[kind], msg=text)
            self.assertIn(f'{posture} ', _stance(joe))
            spec = sketch_spec(b)
            self.assertEqual([o['category'] for o in spec['objects'] if o['id'] != 'dirt-road'], [kind], text)
            top = max(v[2] for m in shapes.room_scenes(spec)[0].meshes if m.group == 'bike-joe' for v in m.verts)
            self.assertAlmostEqual(top, 1.15, delta=0.15, msg=text)

    def test_each_of_two_riders_is_on_the_bike_their_text_names(self):
        p = shot(rider('astride the Red-Bicycle'), {**rider('astride the Blue-Bicycle'), 'name': 'Ann'})
        p['state']['props'] = [{'name': n, 'position': 'on [dirt-road]', 'state': 'moving'} for n in ('Red-Bicycle', 'Blue-Bicycle')]
        self.assertEqual({n: q.mount for n, q in resolve(p, ROAD).items()}, {'Joe': 'Red-Bicycle', 'Ann': 'Blue-Bicycle'})

    def test_sits_on_puts_them_on_the_bike_or_keeps_them_off_it(self):
        def joe(text, sits_on, posture='seated'):
            return resolve(shot({**rider(text, posture), 'sits_on': sits_on}), ROAD)['Joe']
        self.assertEqual(joe('leaning into the bend', 'bike').mount, BIKE)
        for sits_on in ('ground', 'seat'):
            self.assertEqual(joe('seated astride the Old-Motorcycle-Exterior', sits_on).mount, '', sits_on)
        self.assertEqual(joe('standing at the handlebars', 'bike', 'standing').mount, '')
        self.assertEqual(joe('seated astride the Old-Motorcycle-Exterior', '').mount, BIKE)  # unstated: the text

    def test_what_a_bike_only_names_is_no_bike(self):
        for name in ('bicycle-rack', 'bike-path', 'scooter-parking-sign', 'bike-lane'):
            self.assertNotIn(classify_object({'id': name}), BIKES_M, name)
            self.assertEqual(bike_kind(name), '', name)
        self.assertEqual(bike_kind('Motorcycle-Helmet'), '')
        for text in ('seated on the bike rack', 'seated on the bike path'):
            self.assertEqual(resolve(shot(rider(text)), ROAD)['Joe'].mount, '', text)

    def test_a_numbered_or_described_one_is_still_a_bike(self):
        for obj in ({'id': 'motorcycle-1'}, {'id': 'anchor-7', 'label': 'Rusty motorcycle, parked'}):
            self.assertEqual(classify_object(obj), 'motorcycle', obj)
        for name, kind in (('Motorcycle-2', 'motorcycle'), ('Red-Dirt-Bike', 'motorcycle'), ('Road-Bike', 'bicycle'),
                           ('E-Scooter', 'kick_scooter'), ('Vespa-Scooter', 'motorcycle')):
            self.assertEqual(bike_kind(name), kind, name)

    def test_mounted_on_or_straddling_it_is_riding(self):
        for text in ('mounted on the Old-Motorcycle-Exterior', 'straddling his motorcycle'):
            self.assertEqual(resolve(shot(rider(text)), ROAD)['Joe'].mount, BIKE, text)

    def test_the_prop_says_what_his_bike_is(self):
        joe = resolve(shot(rider('astride his bike')), ROAD)['Joe']
        self.assertEqual((joe.mount, joe.bike), (BIKE, 'motorcycle'))

    def test_a_scooter_ridden_by_one_placed_standing_is_a_kick_scooter(self):
        p = shot(rider('riding her scooter', posture='standing'))
        p['state']['props'] = []
        self.assertEqual(resolve(p, ROAD)['Joe'].bike, 'kick_scooter')

    def test_the_block_leaves_the_hands_to_the_action(self):
        self.assertNotIn('hands', _stance(resolve(shot(rider(pose='a pistol in his right hand')), ROAD)['Joe']))

    def test_one_left_behind_is_sized_as_itself_though_its_ref_is_a_vehicle(self):
        self.assertEqual(carried_label(BIKE, lambda name: {'type': 'Vehicle'}), 'motorcycle')

    def test_one_parked_side_on_stands(self):
        for height in (1.05, 0.7):
            anchor = {'id': 'parked-bicycle', 'x': 0.5, 'y': 0.5, 'width_x': 0.18, 'depth_y': 0.05, 'height_m': height}
            spec = {**sketch_spec(blocked(shot(rider()))),
                    'objects': build_sketch_spec({'room_m': [10, 10], 'objects': [anchor], 'zones': []}, [], {})['objects']}
            verts = [v for m in shapes.room_scenes(spec)[0].meshes if m.group == 'parked-bicycle' for v in m.verts]
            wheel = [v for m in shapes.room_scenes(spec)[0].meshes if 'wheel-f' in m.name for v in m.verts]
            span = [max(v[i] for v in verts) - min(v[i] for v in verts) for i in range(3)]
            self.assertAlmostEqual(span[0], 1.8, delta=0.1)
            self.assertAlmostEqual(span[2], height, delta=0.1)
            self.assertLess(max(v[1] for v in wheel) - min(v[1] for v in wheel), 0.1)  # the wheels roll along it


class FallenTests(unittest.TestCase):
    def fallen(self, joe, bike, *others):
        p = shot(joe, *others, bike=bike)
        poses = resolve(p, ROAD)
        (name, _, label, spot), = placed_bikes(p, ROAD, poses)
        self.assertEqual((name, label), (BIKE, 'fallen motorcycle'))
        return poses['Joe'], (spot['x'] * 40, spot['y'] * 60)

    def test_it_lies_over_the_legs_it_pins_clear_of_the_other(self):
        other = actor('Ann', target='Joe', relation='left-of', distance=2)
        joe, at = self.fallen(rider('at [dirt-road]', 'lying on his side', 'lying'),
                              "on its side on [dirt-road] pinning Joe's leg", other)
        x, y = joe.metres((40, 60))
        a = math.radians(joe.axis_deg)
        self.assertGreater((x - at[0]) * math.sin(a) - (y - at[1]) * math.cos(a), 1.0)  # at the feet end
        ann = resolve(shot(rider('at [dirt-road]', 'lying on his side', 'lying'), other), ROAD)['Ann'].metres((40, 60))
        self.assertGreater(math.dist(at, ann), math.dist((x, y), ann))

    def test_it_lies_before_whom_it_covers(self):
        joe, at = self.fallen(rider('at [dirt-road]', 'crouching', 'crouching'),
                              'on its side on [dirt-road] with Joe crouched behind it')
        x, y = joe.metres((40, 60))
        a = math.radians(joe.axis_deg)
        self.assertGreater((at[0] - x) * math.sin(a) - (at[1] - y) * math.cos(a), 0.5)

    def test_left_lying_it_stays_there_once_its_rider_is_up(self):
        p = shot(rider('at [bend-spot]', 'crouching', 'crouching'), bike="on its side on [dirt-road] pinning Joe's leg")
        left = p['state']['props'][0]
        left['lost_and_found'] = True
        self.assertEqual(placed_bikes(p, ROAD, resolve(p, ROAD)), ())
        left['spot'] = {'x': 0.5, 'y': 0.4, 'yaw': 0}
        self.assertEqual([k[3] for k in placed_bikes(p, ROAD, resolve(p, ROAD))], [left['spot']])

    def test_a_fallen_helmet_is_no_fallen_bike(self):
        p = shot(rider('at [dirt-road]', 'crouching', 'crouching'))
        p['state']['props'] = [{'name': 'Motorcycle-Helmet', 'position': 'fallen on [dirt-road] beside Joe', 'state': 'resting'}]
        self.assertEqual(placed_bikes(p, ROAD, resolve(p, ROAD)), ())

    def test_one_standing_parked_is_at_the_hand_of_whoever_is_about_to_get_on(self):
        p = shot(rider('at [dirt-road]', 'standing', 'standing'), bike='parked on [dirt-road] beside Joe')
        poses = resolve(p, ROAD)
        (_, _, label, spot), = placed_bikes(p, ROAD, poses)
        self.assertEqual((label, spot['yaw'], spot['by']), ('motorcycle', poses['Joe'].axis_deg % 360, 'Joe'))
        self.assertAlmostEqual(math.dist((spot['x'] * 40, spot['y'] * 60), poses['Joe'].metres((40, 60))), 0.6)
        self.assertFalse(poses['Joe'].mount)

    def test_one_whose_rider_says_they_stand_beside_it_is_drawn_by_its_make_and_heading(self):
        """Hitchhiker S4 P3, S5 P7: the policeman stands 'beside the motorcycle', 'beside the BMW R90S'."""
        card = {'BMW-R90S-Exterior': {'type': 'Vehicle', 'video_visual_desc': '1970s police motorcycle, silver tank'}}
        for said, drawn in (('on [dirt-road], standing beside the motorcycle, ahead of the BMW', 1),
                            ('on [dirt-road], beside the BMW R90S ahead of the BMW', 1),
                            ('on [dirt-road], beside the BMW', 0), ('on [dirt-road], beside the bike rack', 0)):
            p = shot(rider(said, 'standing', 'standing'))
            p['state']['props'] = [{'name': 'BMW-R90S-Exterior', 'position': 'on [dirt-road] ahead of the BMW',
                                    'heading': 'bend-spot', 'state': 'resting'}]
            bikes = placed_bikes(p, ROAD, resolve(p, ROAD), card.get)
            self.assertEqual(len(bikes), drawn, said)
            for _, _, label, spot in bikes:
                self.assertEqual((label, spot['by']), ('motorcycle', 'Joe'))
                self.assertAlmostEqual(spot['yaw'], 180, delta=5)  # down the road, to the bend

    def test_one_parked_by_nobody_standing_is_left_to_its_anchor(self):
        for joe, bike in ((rider('at [dirt-road]', 'standing', 'standing'), 'parked on [dirt-road]'),
                          (rider('at [dirt-road]', 'crouching', 'crouching'), 'parked on [dirt-road] beside Joe')):
            p = shot(joe, bike=bike)
            self.assertEqual(placed_bikes(p, ROAD, resolve(p, ROAD)), ())

    def test_on_its_side_it_is_as_low_as_it_was_wide(self):
        b = blocked(shot(rider('at [dirt-road]', 'crouching', 'crouching'),
                         bike='fallen on its side on [dirt-road] beside Joe'))
        spec = sketch_spec(b)
        bike = next(o for o in spec['objects'] if o['category'] == 'motorcycle')
        self.assertLess(bike['size_m'][2], bike['size_m'][0])
        zs = [v[2] for m in shapes.room_scenes(spec)[0].meshes if m.group == bike['id'] for v in m.verts]
        self.assertLess(max(zs), 1.0)
        self.assertGreater(min(zs), -0.1)
