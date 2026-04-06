"""Small boats are vehicles: a boat stands in every panel of its place, turned and rigged as last stated."""
import dataclasses
import unittest
from dataclasses import replace

from lib.studio.geometry.blocking.blocking_sketch import block_text
from lib.studio.geometry.blocking.boats import DECK_M, keep_boats, label_of, masts, without_boats
from lib.studio.geometry.blocking.car_track import Spot
from lib.studio.geometry.blocking.lens_clearance import _hides
from lib.studio.geometry.blocking.mannequins import _head
from lib.studio.geometry.blocking.place_lines import seen_boats
from lib.studio.geometry.blocking.resting_spots import carried_box
from lib.studio.geometry.blocking.place_lines import _boat_scale
from lib.studio.geometry.blocking.prompt_block import blocking_block
from lib.studio.geometry.blocking.room_blocking import panel_blocking
from lib.studio.geometry.blocking.sketch_specs import sketch_spec
from lib.studio.geometry.vehicles.seats import is_boat
from lib.studio.qa.panel_lint import vehicle_issues

ANCHORS = {'room_m': [40, 30], 'indoor': False, 'station': [0.5, 0.05], 'objects': [
    {'id': 'cave-cliff', 'label': 'cliff', 'x': 0.5, 'y': 0.95, 'z': 0, 'width_x': 0.6, 'depth_y': 0.05, 'height_m': 8}],
    'zones': [{'id': 'shallows', 'x': 0.5, 'y': 0.5}, {'id': 'landing', 'x': 0.7, 'y': 0.7}]}
REFS = {'Strait-View-Primary': {'name': 'Strait-View-Primary', 'type': 'Outdoor', 'anchor_points': ANCHORS},
        'Boat-Exterior': {'type': 'Vehicle', 'visual_desc': 'A broad low wooden boat with a single mast and a square sail'},
        'Gerakl': {'type': 'Character', 'visual_desc': 'a man'}}


def panel(index, where='on the Boat deck', anchor='shallows', props=(), cut=False, **kw):
    return {'panel_index': index, 'scale': 'WS', 'location_references': ['Strait-View-Primary'], 'references': ['Gerakl'], 'state': {
        'place': 'Strait', 'time_cut': cut, 'props': [dict(p) for p in props], 'actors': [
            {'name': 'Gerakl', 'in_frame': True, 'position': f'at [{anchor}], {where}', 'pose': 'standing',
             'placement': {'anchor': anchor, 'relation': 'at', 'posture': 'standing'}}]}, **kw}


def boat(**kw):
    return {'name': 'Boat', 'position': 'at [shallows]', 'prop_change': '', 'state': 'resting', **kw}


class BoatTests(unittest.TestCase):
    def kept(self, *panels):
        scenes = [{'scene_id': 1, 'panels': list(panels)}]
        keep_boats(scenes, REFS.get)
        return [next((p for p in x['state']['props'] if p['name'] == 'Boat'), None) for x in panels]

    def test_what_is_a_small_boat(self):
        card = lambda text: {'X': {'type': 'Vehicle', 'visual_desc': text}}.get
        self.assertTrue(is_boat('Boat', REFS.get))
        self.assertTrue(is_boat('X', card('an inflatable raft')))
        for text in ('a fibreglass motorboat', 'an open speedboat', 'a single-handed sailing yacht', 'a cabin cruiser',
                     'a harbour patrol boat, 9 m long'):
            self.assertTrue(is_boat('X', card(text)), text)
        for text in ('a superyacht', 'a motor yacht 45 metres long', 'a passenger ferry with lifeboats', 'a navy patrol boat', 'a sedan towing a boat', 'a cable car gondola'):
            self.assertFalse(is_boat('X', card(text)), text)
        self.assertFalse(is_boat('Boat', {'Boat': {'type': 'Object', 'visual_desc': 'a toy boat'}}.get))

    def test_a_boat_a_panel_leaves_out_stays_as_it_was(self):
        """Oldie: the boat was in no panel's props, and its sail came and went."""
        first, told, gone = self.kept(panel(1, props=[boat(heading='cave-cliff', condition='sail furled')]), panel(2),
                                      panel(3, where='on the pebbles', anchor='landing'))
        self.assertEqual((told['position'], told['heading'], told['condition']), ('at [shallows]', 'cave-cliff', 'sail furled'))
        self.assertEqual((gone['position'], gone['condition']), ('at [shallows]', 'sail furled'))
        self.assertNotIn('kept', first)

    def test_a_stated_change_holds_from_there_and_a_rerun_follows_the_text(self):
        panels = [panel(1, props=[boat(condition='sail set')]), panel(2, props=[boat(condition='sail furled')]), panel(3)]
        self.assertEqual([b['condition'] for b in self.kept(*panels)], ['sail set', 'sail furled', 'sail furled'])
        panels[1]['state']['props'][0]['condition'] = 'sail set, oars out'
        self.assertEqual(self.kept(*panels)[2]['condition'], 'sail set, oars out')

    def test_a_time_cut_or_another_place_carries_nothing_over(self):
        self.assertIsNone(self.kept(panel(1, props=[boat()]), panel(2, where='on the pebbles', cut=True))[1])

    def test_a_cut_to_another_place_and_back_keeps_it(self):
        away = panel(2, where='on the sand')
        away['state']['place'], away['location_references'] = 'Dunes', ['Dunes-View-Primary']
        first, elsewhere, back = self.kept(panel(1, props=[boat(condition='sail furled')]), away, panel(3, where='on the pebbles'))
        self.assertIsNone(elsewhere)
        self.assertEqual((back or {}).get('condition'), 'sail furled')

    def boats_of(self, *panels, refs=REFS, **scene):
        keep_boats([{'scene_id': 1, 'panels': list(panels), **scene}], refs.get)
        return [[p['name'] for p in x['state']['props'] if p['name'].startswith('Boat')] for x in panels]

    def test_two_views_of_a_boat_are_one_boat(self):
        refs = {**REFS, 'Boat-Interior-From-Entrance': REFS['Boat-Exterior']}
        inside, outside = ({**boat(), 'name': f'Boat-{view}'} for view in ('Interior-From-Entrance', 'Exterior'))
        self.assertEqual(self.boats_of(panel(1, props=[inside]), panel(2, props=[outside, inside]), refs=refs),
                         [['Boat-Interior-From-Entrance'], ['Boat-Exterior']])

    def test_a_boat_named_by_its_inside_view_is_drawn(self):
        """Oldie: 'Boat-Interior-From-Entrance' was taken for the entrance of a room and left out of the sketch."""
        refs = {**REFS, 'Boat-Interior-From-Entrance': REFS['Boat-Exterior']}
        b = panel_blocking(panel(1, props=[{**boat(), 'name': 'Boat-Interior-From-Entrance'}]), {}, refs.get, '16:9')
        self.assertEqual([o['label'] for o in sketch_spec(b)['objects'] if o['category'] == 'boat'], ['sailing boat'])

    def test_a_cutaway_to_another_place_has_no_second_boat(self):
        def away():
            p = panel(2, props=[boat()])
            p['state'].update(place='Dunes', actors=[])
            p['location_references'] = ['Dunes-View-Primary']
            return p
        self.assertEqual(self.boats_of(panel(1, props=[boat()]), away(), panel(3)), [['Boat'], [], ['Boat']])
        cut = {**away(), 'references': ['Boat-Exterior', 'Gerakl']}
        self.boats_of(panel(1, props=[boat()]), cut, panel(3))
        self.assertEqual(cut['references'], ['Gerakl'])
        self.assertEqual(self.boats_of(panel(1, props=[boat()]), away()), [['Boat'], ['Boat']])  # it sailed there

    def test_a_moored_boat_told_of_only_on_the_water_stays_moored(self):
        """Oldie: 'afloat on [strait-water]' took the boat and Gerakl 56 m off the cave he talks to."""
        refs = {**REFS, 'Strait-View-Primary': {**REFS['Strait-View-Primary'], 'anchor_points': SHORE}}
        def after(now='afloat on [bay-water]', **first):
            a = panel(1, anchor='landing', props=[boat(**{'position': 'at [landing]', **first})])
            b = panel(2, anchor='bay-water', props=[boat(position=now)])
            self.boats_of(a, b, refs=refs)
            return b['state']['props'][0]['position'], b['state']['actors'][0]['placement']['anchor']
        self.assertEqual(after(), ('at [landing], afloat on [bay-water]', 'landing'))
        herd = {'name': 'Herd', 'position': 'packed in the Boat on [bay-water]'}
        a, b = panel(1, anchor='landing', props=[boat(position='at [landing]')]), panel(2, props=[boat(position='on [bay-water]'), herd])
        self.boats_of(a, b, refs=refs)
        self.assertEqual(b['state']['props'][1]['position'], 'packed in the Boat on [landing]')
        self.assertEqual(after(speed_kmh=6), ('afloat on [bay-water]', 'bay-water'))
        self.assertEqual(after('on [bay-water] below [cliff-path]'), ('at [landing], on [bay-water] below [cliff-path]', 'landing'))
        self.assertEqual(after('on [bay-water] by [far-bank]')[0], 'on [bay-water] by [far-bank]')

    def test_a_mast_stands_before_nobody_in_a_close_shot(self):
        p = panel(1, props=[boat(heading='cave-cliff')], scale='MS')
        for view in ('Primary', 'Opposite', 'Ortho-Primary', 'Ortho-Opposite'):
            refs = {**REFS, f'Strait-View-{view}': {**REFS['Strait-View-Primary'], 'name': f'Strait-View-{view}'}}
            b = panel_blocking({**p, 'location_references': [f'Strait-View-{view}']}, {}, refs.get, '16:9')
            self.assertFalse(_hides(b.camera.position, _head(b.poses['Gerakl'], b.room_m), masts(b.boats, b.room_m)), view)

    def aboard(self, *panels):
        self.kept(*panels)
        return [p['state']['actors'][0].get('aboard') for p in panels]

    def test_whoever_is_aboard_stays_aboard_until_they_leave(self):
        """Oldie: 'foot pinning the Boat' stood Gerakl on the pebbles, the boat elsewhere."""
        on, pins, off = panel(1, props=[boat()]), panel(2, where='foot pinning the Boat'), panel(3, where='beside the beached Boat')
        self.assertEqual(self.aboard(on, pins, off, panel(4, where='at ease')), [None, 'Boat', None, None])
        self.assertEqual(self.aboard(on, panel(2, where='at ease', anchor='landing')), [None, None])
        self.assertEqual(self.aboard(on, panel(2, where='on [wet-pebble-beach], at ease')), [None, None])
        b = panel_blocking(pins, {}, REFS.get, '16:9')
        self.assertAlmostEqual(b.poses['Gerakl'].floor_m, DECK_M)

    def test_an_action_takes_them_off(self):
        on = panel(1, props=[boat()])
        on['state']['actors'][0]['motion_action'] = 'Gerakl steps onto the wet pebbles'
        self.assertEqual(self.aboard(on, panel(2, where='at ease')), [None, None])

    def test_whoever_is_aboard_stands_on_its_deck(self):
        b = panel_blocking(panel(1, props=[boat(condition='sail furled', heading='cave-cliff')]), {}, REFS.get, '16:9')
        self.assertAlmostEqual(b.poses['Gerakl'].floor_m, DECK_M)
        self.assertEqual(round(b.boats[0].box['yaw']), 180)  # the cliff is at the far end
        ashore = panel_blocking(panel(1, 'beside the beached Boat', 'landing', [boat()]), {}, REFS.get, '16:9')
        self.assertEqual(ashore.poses['Gerakl'].floor_m, 0)

    def test_the_block_and_the_sketch_have_its_bow_and_sail(self):
        b = panel_blocking(panel(1, props=[boat(condition='sail furled', heading='cave-cliff')]), {}, REFS.get, '16:9')
        [line] = [x for x in block_text(b).splitlines() if x.startswith('- Boat:')]
        self.assertIn('its bow away from the lens, sail furled', line)
        [drawn] = [o for o in sketch_spec(b)['objects'] if o['category'] == 'boat']
        self.assertEqual(drawn['label'], 'sailing boat, furled')

    def test_the_sail_of_the_label(self):
        for said, want in (('sail set', ', canvas up'), ('full sail, oars shipped', ', canvas up'), ('sail lowered', ', furled'), ('', '')):
            self.assertEqual(label_of('Boat', said, REFS.get), 'sailing boat' + want, said)

    def test_a_mast_makes_no_sailing_boat_of_one_under_power(self):
        for text, want in (('a motor launch with a wheelhouse and a short radar mast', 'cabin motor boat'),
                           ('a sailing yacht with a cabin and an auxiliary engine', 'cabin sailing boat'), ('a boat with one mast', 'sailing boat')):
            self.assertEqual(label_of('X', '', {'X': {'visual_desc': text}}.get), want, text)

    def test_a_cargo_boat_is_bigger_than_a_fishing_one(self):
        cargo = {'X': {'visual_desc': 'A broad-beamed, wide-bellied wooden boat with one mast'}}
        self.assertEqual(label_of('X', '', cargo.get), 'broad sailing boat')
        self.assertGreater(carried_box('broad sailing boat')[1], carried_box('sailing boat')[1])

    def test_every_shot_of_it_tells_its_one_size_also_from_on_board(self):
        whole = panel(1, props=[boat()])
        aboard = panel(2, props=[boat()], camera_position='behind Gerakl, over his shoulder')
        aboard['scale'] = 'MS'
        for p in (whole, aboard):
            b = panel_blocking(p, {}, REFS.get, '16:9')
            lines = [l for l in blocking_block(b).split('\n') if l.startswith('- Boat:')]
            self.assertEqual(len(lines), 1)
            self.assertIn('7 m long, 2.4 m wide', lines[0])
            self.assertIn('Gerakl and all it carries are inside that one hull', lines[0])

    def test_its_lie_to_the_shore_and_who_stands_where_on_it_are_told(self):
        sea = {'id': 'sea', 'label': 'open sea', 'x': 0.25, 'y': 0.5, 'width_x': 0.5, 'depth_y': 1, 'height_m': 0.1}
        b = panel_blocking(panel(1, props=[boat()]), {}, REFS.get, '16:9')
        b = dataclasses.replace(b, anchors={**ANCHORS, 'objects': [*ANCHORS['objects'], sea]})
        for yaw, lie in ((180, 'along the shore, the beach off its starboard'), (0, 'along the shore, the beach off its port'),
                         (90, 'across the shore, its bow to the beach'), (270, 'across the shore, its stern to the beach')):
            at = Spot(18, 15, yaw)
            x, y = at.at(0, 2.5)
            turned = dataclasses.replace(b, boats=(b.boats[0]._replace(box={'x': 18 / 40, 'y': 0.5, 'yaw': yaw}),),
                                         poses={'Gerakl': dataclasses.replace(b.poses['Gerakl'], x=x / 40, y=y / 30)})
            line = _boat_scale(turned, 'Boat')
            self.assertIn(lie, line)
            self.assertIn('Gerakl in its bow', line)

    def test_a_boat_in_the_water_is_told_to_float(self):
        sea, reef = ({'id': i, 'label': i, 'x': x, 'y': 0.5, 'width_x': w, 'depth_y': 1, 'height_m': 0.1} for i, x, w in (('sea', 0.25, 0.5), ('reef', 0.25, 0.05)))
        b = panel_blocking(panel(1, props=[boat()]), {}, REFS.get, '16:9')
        at = {'x': 18 / 40, 'y': 0.5, 'yaw': 180}
        for objects, cam_x, beached, floats, open_water in (((sea,), 1, False, True, True), ((sea, reef), 1, False, True, False), ((sea,), 16, False, True, False),
                                                            ((sea,), 1, True, False, False)):
            shot = dataclasses.replace(b, anchors={**ANCHORS, 'objects': [*objects]}, boats=(b.boats[0]._replace(box=at, beached=beached),),
                                       camera=dataclasses.replace(b.camera, position=(cam_x, 15, 1.6)))
            line = _boat_scale(shot, 'Boat')
            self.assertEqual(('It is afloat' in line, 'nothing but water between' in line), (floats, open_water), (cam_x, beached))

    def test_a_boat_is_beached_by_its_position_or_condition_and_a_hauled_sail_beaches_none(self):
        for said, beached in (({}, False), ({'position': 'beached at [landing]'}, True), ({'condition': 'beached, sail furled'}, True),
                              ({'condition': 'hauled up on the pebbles'}, True), ({'condition': 'sail hauled up'}, False)):
            [there] = panel_blocking(panel(1, props=[{**boat(), **said}]), {}, REFS.get, '16:9').boats
            self.assertEqual(there.beached, beached, said)

    def test_a_boat_named_by_its_inside_view_is_told_of_once(self):
        b = panel_blocking(panel(1, props=[{**boat(), 'name': 'Boat-Interior-From-Entrance'}]), {}, {**REFS, 'Boat-Interior-From-Entrance': REFS['Boat-Exterior']}.get, '16:9')
        self.assertEqual(sum(l.startswith('- Boat') for l in blocking_block(b).split('\n')), 1)

    def test_a_boat_is_nothing_lost(self):
        left = without_boats(panel(1, props=[boat(), {'name': 'Club'}]), REFS.get)
        self.assertEqual([p['name'] for p in left['state']['props']], ['Club'])


SHORE = {'room_m': [60, 40], 'indoor': False, 'station': [0.5, 0.05], 'objects': [
    {'id': 'bay-water', 'label': 'Bay Water', 'x': 0.25, 'y': 0.5, 'z': 0, 'width_x': 0.5, 'depth_y': 1, 'height_m': 0.1}],
    'zones': [{'id': 'landing', 'x': 0.52, 'y': 0.5}, {'id': 'offing', 'x': 0.2, 'y': 0.5}, {'id': 'yard', 'x': 0.9, 'y': 0.5},
              {'id': 'far-bank', 'x': 0.2, 'y': 0.95},
              {'id': 'cliff-path', 'x': 0.55, 'y': 0.65}]}
KINDS = {'sailing boat': 'a low wooden boat with a mast', 'open boat': 'a rowing boat with no mast', 'motor boat': 'a speedboat with a windscreen',
         'cabin motor boat': 'a motorboat with a glazed wheelhouse', 'cabin sailing boat': 'a small yacht, one mast, a cabin'}


class ShoreTests(unittest.TestCase):
    """Where a boat lies and which way it points is the place's and its own, whatever stands on its hull."""

    def blocking(self, where, anchor, kind='cabin motor boat', **kw):
        refs = {**REFS, 'Strait-View-Primary': {**REFS['Strait-View-Primary'], 'anchor_points': SHORE},
                'Boat-Exterior': {'type': 'Vehicle', 'visual_desc': KINDS[kind]}}
        return panel_blocking(panel(1, where, anchor, [boat(**{'position': f'at [{anchor}]', **kw})]), {}, refs.get, '16:9')

    def stands(self, *args, **kw):
        b = self.blocking(*args, **kw)
        [it] = b.boats
        spot, (width, length) = Spot.of_box(it.box, b.room_m), carried_box(it.label)
        return b, spot, width, length

    def test_every_kind_lies_at_the_waterline_its_bow_ashore(self):
        for kind in KINDS:
            b, spot, _, length = self.stands('on the sand beside the Boat', 'landing', kind)
            self.assertEqual(b.boats[0].label, kind)
            self.assertAlmostEqual(spot.at(0, length / 2)[0], 31, msg=kind)  # the water ends at 30 m
            self.assertEqual(round(spot.yaw), 90, kind)

    def test_a_stated_bow_turns_it_and_it_still_lies_in_the_water(self):
        _, spot, width, _ = self.stands('on the sand beside the Boat', 'landing', heading='[far-bank]')
        self.assertNotEqual(round(spot.yaw), 90)
        self.assertLess(spot.x, 30)

    def test_afloat_it_stays_at_its_anchor_along_the_shore(self):
        _, spot, *_ = self.stands('on the Boat deck', 'offing')
        self.assertEqual((round(spot.x), round(spot.y), round(spot.yaw)), (12, 20, 180))

    def test_far_inland_it_lies_where_it_is(self):
        _, spot, *_ = self.stands('on the gravel beside the Boat', 'yard')
        self.assertEqual(round(spot.x), 54)

    def test_nobody_ashore_is_inside_the_hull(self):
        b, spot, width, length = self.stands('on the gravel beside the Boat', 'yard')
        right, ahead = spot.local(*b.poses['Gerakl'].metres(b.room_m))
        self.assertTrue(abs(right) > width / 2 or abs(ahead) > length / 2)
        self.assertEqual(b.poses['Gerakl'].floor_m, 0)

    def test_on_a_sheet_of_water_it_is_at_what_it_lies_by(self):
        """Oldie: 'afloat on [strait-water] at [landing]' stood in the middle of the strait."""
        for where, x in (('on [bay-water] at [landing]', 27), ('on [bay-water] close under [landing]', 27), ('on [bay-water]', 15)):
            _, spot, *_ = self.stands('on the Boat deck', 'landing', position=f'afloat {where}')
            self.assertAlmostEqual(spot.x, x, delta=1, msg=where)

    def test_aboard_they_are_where_their_words_say(self):
        ahead = {}
        for said in ('on the Boat deck', 'in the bow of the Boat, on the Boat', 'at the tiller on the Boat', 'in the Boat wheelhouse'):
            b, spot, *_ = self.stands(said, 'offing')
            ahead[said] = spot.local(*b.poses['Gerakl'].metres(b.room_m))[1]
        deck, bow, tiller, wheel = ahead.values()
        self.assertTrue(tiller < deck < wheel < bow, ahead)

    def test_a_hull_cut_by_the_frame_is_told_by_its_end_in_it(self):
        b = self.blocking('on the sand beside the Boat', 'landing')
        x, y = Spot.of_box(b.boats[0].box, b.room_m).at(0, carried_box(b.boats[0].label)[1] * 0.45)
        near = replace(b, camera=replace(b.camera, position=(x + 2, y - 3, 1.6), target=(x + 1, y, 0.6), hfov=30, vfov=17))
        self.assertIn('only its bow in it', seen_boats(near)['Boat'][1])

    def test_the_kind_is_drawn_on_the_hull(self):
        for kind in KINDS:
            [drawn] = [o for o in sketch_spec(self.blocking('on the Boat deck', 'offing', kind))['objects'] if o['category'] == 'boat']
            self.assertEqual(drawn['label'], kind)


class VehicleIssueTests(unittest.TestCase):
    def found(self, *conditions, action='looks up'):
        return [i.panel_index for i in vehicle_issues({'panels': [
            {'panel_index': i, 'state': {'place': 'Strait', 'actors': [{'name': 'Gerakl', 'motion_action': action}],
                                         'props': [boat(condition=c)]}} for i, c in enumerate(conditions, 1)]}, 1)]

    def test_a_sail_that_changes_across_a_cut_is_sent_back(self):
        self.assertEqual(self.found('sail set', 'sail furled'), [2])
        self.assertEqual(self.found('sail set', '', 'sail furled'), [3])

    def test_a_lowered_sail_or_a_kept_one_passes(self):
        self.assertEqual(self.found('sail set', 'sail furled', action='lowers the sail'), [])
        self.assertEqual(self.found('sail set', 'sail set'), [])

    def test_a_sail_other_than_its_picture_is_sent_back_once(self):
        refs = {'Boat-Exterior': {'type': 'Vehicle', 'visual_desc': 'a wooden boat, its square sail furled on the yard'}}
        def found(*said):
            return [i.panel_index for i in vehicle_issues({'panels': [{'panel_index': i, 'state': {'place': 'Strait', 'actors': [], 'props': [
                boat(heading='landing', condition=c)]}} for i, c in enumerate(said, 1)]}, 1, refs.get) if 'picture' in i.message]
        self.assertEqual(found('sail set full', 'sail set full'), [1])
        self.assertEqual(found('sail furled', ''), [])

    def test_a_boat_with_no_heading_is_asked_for_it_once(self):
        def found(*headings):
            return [i.panel_index for i in vehicle_issues({'panels': [{'panel_index': i, 'state': {'place': 'Strait', 'actors': [], 'props': [
                boat(heading=h), {'name': 'Club'}]}} for i, h in enumerate(headings, 1)]}, 1, REFS.get)]
        self.assertEqual(found('', ''), [1])
        self.assertEqual(found('cave-cliff', ''), [])

    def test_a_boat_only_on_a_wide_water_is_asked_what_it_lies_by(self):
        refs = {**REFS, 'Strait-View-Primary': {**REFS['Strait-View-Primary'], 'anchor_points': SHORE}}
        def found(*positions):
            return [i.panel_index for i in vehicle_issues({'panels': [{'panel_index': i, 'state': {'place': 'Strait', 'actors': [], 'props': [
                boat(heading='landing', position=p)]}} for i, p in enumerate(positions, 1)]}, 1, refs.get)]
        self.assertEqual(found('afloat on [bay-water]', 'afloat on [bay-water]'), [1])
        self.assertEqual(found('afloat on [bay-water] close under [landing]', 'at [offing]'), [])
