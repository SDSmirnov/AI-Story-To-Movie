"""Room blocking far figures behavior."""
import unittest


class FarFigureTests(unittest.TestCase):
    """S6P1: five fighters 50 px tall in a WS sent five portrait cards; far, they are one text line each."""
    def blocking(self):
        from lib.studio.geometry.blocking.blocking import Camera
        from lib.studio.geometry.positions.positions import Pose
        from lib.studio.geometry.blocking.room_model import RoomBlocking
        poses = {'Hero': Pose(0.5, 0.1, 180, 'standing', None, 'placement'),
                 'Guard': Pose(0.5, 0.9, 0, 'standing', None, 'placement'),
                 'Guard-2': Pose(0.52, 0.9, 0, 'standing', None, 'placement')}
        return RoomBlocking('Arena', 'View-Primary', Camera((5.0, 0.0, 1.6), (5.0, 50.0, 1.3), 60.0, 34.0), poses,
                            (10, 50), 10.0, {}, None, (16, 9), 0.0)

    def test_a_far_person_is_a_text_line_not_a_reference(self):
        from lib.studio.geometry.blocking.annotation import far_figures
        actors = [{'name': n, 'visual_ref': r, 'in_frame': True} for n, r in
                  (('Hero', 'Hero'), ('Guard', 'Guard'), ('Guard-2', 'Guard'))]
        self.assertEqual({r: (n, round(m)) for r, (n, m) in far_figures(self.blocking(), actors, set()).items()},
                         {'Guard': ('Guard', 45)})
        self.assertEqual(far_figures(self.blocking(), actors, {'Guard'}), {})  # the focus keeps its card

    def test_a_prop_only_far_people_hold_goes_without_a_reference(self):
        """Dopusk S8P1: the rifles of soldiers 87 m off took one of ten image slots."""
        from lib.studio.geometry.blocking.annotation import _far_held
        held = lambda text: {'actors': [{'name': n} for n in ('Hero', 'Guard', 'Guard-2')],
                             'props': [{'name': 'Rifles', 'position': text}]}
        self.assertEqual(_far_held(self.blocking(), held("raised in Guard's hands")), {'Rifles'})
        for text in ("raised in Guard's hands, aimed at Hero", "in Hero's right hand", 'lying on the sand'):
            self.assertEqual(_far_held(self.blocking(), held(text)), set())

    def test_references_go_nearest_first(self):
        from dataclasses import replace
        from lib.studio.geometry.blocking.annotation import _nearest_first
        b = replace(self.blocking(), props=(('Urn', 'altar'),),
                    anchors={'objects': [{'id': 'altar', 'x': 0.5, 'y': 0.5}], 'zones': []})
        state = {'actors': [{'name': 'Guard', 'visual_ref': 'Guard'}, {'name': 'Hero', 'visual_ref': 'Hero-Wet'}],
                 'props': [{'name': 'Knife', 'position': "in Hero's right hand"}, {'name': 'Urn', 'position': 'on [altar]'}]}
        self.assertEqual(_nearest_first(b, state, ['Crab', 'Guard', 'Urn', 'Knife', 'Hero-Wet']),
                         ['Knife', 'Hero-Wet', 'Urn', 'Guard', 'Crab'])

    def test_someone_far_outdoors_has_their_height_in_the_frame_stated(self):
        """Dopusk S3P1: 'mid-ground, 12.9 m from the lens' drew a Ninja three times his size."""
        from dataclasses import replace
        from lib.studio.geometry.blocking.people_lines import actor_lines
        b = replace(self.blocking(), scale='WS', anchors={'room_m': [10, 50], 'objects': [], 'zones': []})
        lines = {line[2:].split(' (')[0]: line for line in actor_lines(b)}
        self.assertIn("size: head to feet 6% of the frame's height", lines['Guard'])  # 1.75 m, 45 m off, 34° high
        long_lens = replace(b, camera=replace(b.camera, vfov=2.0))  # taller than the frame: the shot size tells it
        for other in (replace(b, scale='CU'), long_lens):
            self.assertTrue(all('size:' not in line for line in actor_lines(other)))

    def test_the_render_lists_far_figures_with_their_look_and_distance(self):
        from lib.studio.geometry.blocking.annotation import far_block
        panel = {'far_refs': [{'name': 'Guard', 'ref': 'Guard', 'm': 44}]}
        self.assertEqual(far_block(panel, {'Guard': {'video_visual_desc': 'a stooped man in grey'}}.get).splitlines()[1],
                         '- Guard — a stooped man in grey — 44 m from the camera')
        self.assertEqual(far_block({}, {}.get), '')


class PlacedVoiceTests(unittest.TestCase):
    def test_the_off_screen_mark_follows_the_camera(self):
        """Unforgiven S2P6: the Kid spoke in frame, marked off-screen; in S2P4 the other way round."""
        from lib.studio.geometry.blocking.annotation import _placed_voices
        actors = [{'name': 'Kid', 'in_frame': True, 'lips': 'seen'}, {'name': 'Ned', 'in_frame': False}, {'name': 'Slim', 'in_frame': True}]
        said = ('Kid (male, off-screen, from the ledge): “Shoot.”\nNed (male): “No.”\nNed: “No.”\n'
                'Slim (male, off-screen): “Davey!”\nVoice (male, off-screen, from the radio): “Go.”')
        self.assertEqual(_placed_voices(said, actors, {'Slim'}).splitlines(),
                         ['Kid (male): “Shoot.”', 'Ned (male, off-screen): “No.”', 'Ned (off-screen): “No.”',
                          'Slim (male, off-screen): “Davey!”', 'Voice (male, off-screen, from the radio): “Go.”'])


    def test_a_voice_from_a_seat_is_whoever_sits_in_it(self):
        """Hitchhiker E02 S5P3: 'Voice (…, from the front-passenger seat)' lost the passenger's voice."""
        from lib.studio.geometry.blocking.annotation import _placed_voices
        actors = [{'name': 'Fish', 'in_frame': False, 'vehicle_position': 'front-passenger'}]
        said = 'Voice (male, off-screen, from the {}): “Never.”'.format
        self.assertEqual(_placed_voices(said('front-passenger seat'), actors, set()),
                         'Fish (male, off-screen, from the front-passenger seat): “Never.”')
        for where in ('driver seat', 'radio'):
            self.assertEqual(_placed_voices(said(where), actors, set()), said(where))

    def test_a_mark_stays_when_the_camera_sees_no_lips(self):
        """Oldie S2P7: Scylla from behind, her label in Cyrillic."""
        from lib.studio.geometry.blocking.annotation import _placed_voices
        said = 'Сцилла (female, off-screen, from the cave): “Моя половина.”'
        person = {'Сцилла': 'Stsilla'}.get
        for lips, want in (('away', said), ('faceless', said), ('seen', 'Сцилла (female): “Моя половина.”')):
            self.assertEqual(_placed_voices(said, [{'name': 'Stsilla', 'in_frame': True, 'lips': lips}], set(), person), want)
        gone = [{'name': 'Stsilla', 'in_frame': False}]
        self.assertEqual(_placed_voices('Сцилла (f): “Я.”', gone, set(), person), 'Сцилла (f, off-screen): “Я.”')


class LipsTests(unittest.TestCase):
    def lips(self, facing, card=None, y=0.1, motion=''):
        from dataclasses import replace
        from lib.studio.geometry.blocking.annotation import lips
        b = FarFigureTests().blocking()
        b = replace(b, framed=frozenset({'Hero'}), poses={'Hero': replace(b.poses['Hero'], facing_deg=facing, y=y)}, scale='WS')
        return lips(b, {'name': 'Hero', 'motion_action': motion}, card or {})

    def test_lips_follow_the_face_the_camera_sees(self):
        self.assertEqual(self.lips(0), 'seen')     # toward the entrance, where the lens stands
        self.assertEqual(self.lips(90), 'seen')    # in profile
        self.assertEqual(self.lips(180), 'away')
        self.assertEqual(self.lips(0, y=0.9), 'far')
        self.assertEqual(self.lips(0, {'faceless': True}), 'faceless')

    def test_a_back_that_turns_in_the_clip_is_left_open(self):
        self.assertEqual(self.lips(180, motion='turns to the camera and shouts'), '')


class RunTests(unittest.TestCase):
    def test_a_run_longer_than_its_clip_is_noted(self):
        from types import SimpleNamespace as NS
        from lib.studio.geometry.blocking.panel_checks import _too_fast
        pose = NS(rides=None, animal=False, metres=lambda room: (5.0, 2.0))
        b = NS(poses={'Slim': pose}, room_m=(10, 100), anchors={'room_m': [10, 100], 'objects': [
            {'id': 'big-rock', 'label': 'Rock', 'x': 0.5, 'y': 0.7, 'width_x': 0.1, 'depth_y': 0.02}], 'zones': []})
        run = lambda s, way='back to': {'duration': s, 'state': {'actors': [
            {'name': 'Slim', 'motion_action': f'runs {way} [big-rock]'}]}}
        self.assertEqual(len(_too_fast(run(5), b)), 1)
        self.assertEqual(_too_fast(run(10), b), [])
        self.assertEqual(_too_fast(run(5, 'toward'), b), [])  # on the way, not there
