"""A prop in a hand is drawn: its kind, how the words hold it, the arm with it; an insert follows it."""
import math
import unittest

from lib.core.prompts import HOLDS
from lib.studio.geometry.blocking.blocking import project
from lib.studio.geometry.blocking.prompt_block import blocking_block
from lib.studio.geometry.blocking.room_blocking import panel_blocking
from lib.studio.geometry.blocking.sketch_specs import sketch_spec
from lib.studio.geometry.render3d import bodies, held, mesh_prims

ANCHORS = {'room_m': [30, 30], 'zones': [{'id': 'yard', 'x': 0.5, 'y': 0.5}, {'id': 'gate', 'x': 0.5, 'y': 0.4}], 'objects': []}


def shot(prop='Crowbar', position="held low in Bob's right hand", change='unchanged', scale='WS', posture='standing', motion='',
         pose='', card='', hold=None):
    refs = {'Bob': {'name': 'Bob', 'type': 'Character'}, prop: {'name': prop, 'type': 'Object', 'visual_desc': card},
            **{f'Yard-{v}': {'name': f'Yard-{v}', 'type': 'Outdoor'} for v in ('View-Primary', 'View-Opposite')}}
    refs['Yard-View-Primary']['anchor_points'] = ANCHORS
    panel = {'panel_index': 1, 'scale': scale, 'location_references': ['Yard-View-Primary'],
             'drama_requirements': {'shot_scale': scale, 'focus_priority': {'primary_target': 'Bob' if scale == 'WS' else prop}},
             'state': {'actors': [{'name': 'Bob', 'in_frame': True, 'pose': pose or posture, 'motion_action': motion,
                                   'placement': {'anchor': 'yard', 'relation': 'at', 'posture': posture}}],
                       'props': [{'name': prop, 'position': position, 'prop_change': change, 'state': 'held', **({} if hold is None else {'hold': hold})}]}}
    return panel_blocking(panel, None, refs.get, '16:9')


def grips(**said):
    return [(h.kind, h.how) for _, h in shot(**said).grips]


class KindTests(unittest.TestCase):
    def test_a_name_tells_the_kind_whatever_else_it_says(self):
        for name, kind in (('Crowbar', 'pole'), ('Spencer-Rifle', 'long gun'), ('Snub-Nosed-38-Revolver', 'pistol'),
                           ('Lighter-Gun', 'small'), ('Butcher-Knife', 'blade'), ('Car-Key', 'small'), ('T91-Assault-Rifle', 'long gun')):
            self.assertEqual(held.shape(name)[0], kind, name)

    def test_an_unknown_thing_is_drawn_only_when_its_card_says_it_is_long(self):
        self.assertIsNone(held.shape('Green-Dress'))
        self.assertEqual(held.shape('Sedimentator', 'Overall length ~78 cm, a flared muzzle.'), ('long gun', 0.78))
        self.assertIsNone(held.shape('Radar', 'Overall length ~12 cm.'))

    def test_a_cards_length_counts_near_the_kinds_own(self):
        self.assertEqual(held.shape('Revolver', 'Overall length about 17 cm')[1], 0.17)
        self.assertEqual(held.shape('Revolver', 'Overall length 170 cm')[1], 0.28)


class HowTests(unittest.TestCase):
    def test_the_words_place_the_hand(self):
        self.assertEqual(grips(), [('pole', 'low')])
        self.assertEqual(grips(position="raised in Bob's two hands above his head"), [('pole', 'raised')])
        self.assertEqual(grips(prop='Magnum', position="held in Bob's right hand"), [('pistol', 'low')])

    def test_the_stated_hold_wins_over_the_words(self):
        for hold in HOLDS:
            self.assertEqual(grips(position="held low in Bob's right hand", hold=hold), [('pole', hold)])

    def test_words_place_the_hand_when_no_hold_or_no_word_of_the_list_is_stated(self):
        for hold in (None, '', 'behind his back'):
            self.assertEqual(grips(position="raised in Bob's right hand", hold=hold), [('pole', 'raised')], hold)

    def test_a_hold_the_words_leave_unsaid_is_told_to_the_render(self):
        said = {(position, hold): blocking_block(shot(position=position, hold=hold)) for position, hold in (
            ("held in Bob's right hand", 'raised'), ("held in Bob's right hand", 'face'), ("held in Bob's right hand", 'low'),
            ("raised in Bob's right hand", 'raised'))}
        for key, line in zip(said, ("(held in Bob's right hand, raised", "(held in Bob's right hand, at the face", "(held in Bob's right hand;",
                                    "(raised in Bob's right hand")):
            self.assertIn(line, said[key])

    def test_the_holders_pose_says_it_too(self):  # Dopusk S2P8: 'aimed' stood in the pose only
        self.assertEqual(grips(prop='Magnum', position="held in Bob's right hand", pose='standing, Magnum aimed at the gate'),
                         [('pistol', 'aimed')])

    def test_neither_the_target_nor_the_place_says_how_it_is_held(self):
        """Prize-v3: a handkerchief on the [raised-stage-platform] went over his head; Sevens.07: a gun aimed at Stanton's chest
        stood at her own."""
        for text, at in (("in Jane's right hand on [raised-stage-platform]", 'low'), ("in her right hand, aimed at Stanton-Frelaine's chest", 'aimed'),
                         ('against his cheek, aimed down at Jim', 'face'), ('extended downward in her right hand', 'low')):
            self.assertEqual(held.how(text), at, text)

    def test_what_is_in_a_pocket_is_in_no_hand(self):
        self.assertEqual(grips(prop='Magnum', position="worn in Bob's right rear pocket"), [])


class DrawnTests(unittest.TestCase):
    def meshes(self, *holds):
        with mesh_prims._collect() as made:
            bodies.build_mannequin({'id': 'bob', 'color': (1, 0, 0), 'hip': [0, 0], 'head': [0, 0, 1.6], 'yaw_pitch': [0, 0],
                                    'body_yaw': 0, 'posture': 'standing', 'holds': holds})
        return {m.name: m for m in made}

    def test_the_hand_goes_where_the_prop_is(self):
        def hand(how, left=False):
            made = self.meshes(['pole', 0.9, how, left, False])
            self.assertIn('bob-prop', made)
            z = [v[2] for v in made[f"bob-hand-{-1 if left else 1}"].verts]
            return sum(z) / len(z)
        self.assertGreater(hand('raised'), 1.6)
        self.assertLess(hand('low'), 1.0)
        self.assertGreater(hand('raised', left=True), 1.6)

    def test_empty_hands_are_drawn_as_before(self):
        self.assertFalse([n for n in self.meshes() if 'prop' in n])

    def test_the_sketch_holds_it(self):
        self.assertEqual(sketch_spec(shot())['views'][0]['mannequins'][0]['holds'], [['pole', 0.9, 'low', False, False]])


class InsertTests(unittest.TestCase):
    """Dopusk S2P4: the lens aimed under the crowbar and its lift left the frame."""
    LIFT = dict(scale='CU', posture='crouching', motion='stands up', change="lifted high over the man's head")

    def test_an_insert_holds_the_prop(self):
        b = shot(scale='CU')
        self.assertEqual(b.insert, 'held')
        u, v, z = project(b.camera, self.middle(b))
        self.assertTrue(z > 0 and abs(u - 0.5) < 0.1 and abs(v - 0.5) < 0.1, (u, v))

    def test_a_lift_gets_room_above_and_keeps_the_prop(self):
        still, lifted = shot(scale='CU', posture='crouching'), shot(**self.LIFT)
        self.assertGreater(lifted.camera.target[2], still.camera.target[2] + 0.1)
        u, v, _ = project(lifted.camera, self.middle(lifted))
        self.assertTrue(0 < u < 1 and 0.5 < v < 1, (u, v))

    @staticmethod
    def middle(b):
        (_, h), pose = b.grips[0], b.poses['Bob']
        body = sketch_spec(b)['views'][0]['mannequins'][0]
        grip = bodies.grip_of(h, pose.posture, body['seat_z'], pose.head_z)
        return bodies._offset((*body['hip'], 0.0), body['body_yaw'], 0, *held.middle(h, *grip))

    def test_a_direction_is_a_unit(self):
        for how in ('low', 'face', 'chest', 'aimed', 'raised'):
            for kind in ('small', 'long gun', 'pistol', 'blade', 'pole'):
                for posture, seat, head in (('standing', 0.45, 1.6), ('seated', 0.45, 1.2), ('crouching', 0.45, 0.9), ('lying', 0.45, 0.2)):
                    _, direction = bodies.grip_of(held.Held(kind, 0.5, how), posture, seat, head)
                    self.assertAlmostEqual(math.hypot(*direction), 1.0, delta=0.02, msg=(how, kind, posture))
