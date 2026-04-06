"""Prompt builder unseen behavior."""
import unittest


class UnseenWatchersTests(unittest.TestCase):
    def panel(self, **extra):
        watcher = {'name': 'Janet', 'in_frame': False, 'pos': {'x_m': 3.2, 'y_m': 32.5}}
        return {'state': {'actors': [{'name': 'Netman', 'in_frame': True}, watcher]},
                'visual_start': 'MS 36mm eye-level\nNetman: standing\nJanet: seated, gaze:sand-floor',
                'visual_end': 'Netman: falling\nJanet: seated, chin lifted',
                'motion_prompt': '0s Janet: seated.\n2.0s→2.8s: Netman folds; CONCURRENT: Janet chin lifts 5°\n'
                                 '2.8s→4.0s: Netman collapses; Janet chest rises.', **extra}

    def test_a_watcher_the_blocking_leaves_out_stays_out_of_the_clip(self):
        """S5P2: the couple in the stands acted in Pass 3's motion, so the clip took their refs and drew them by the
        fighters the frame held."""
        from lib.animation.prompt_builder import off_screen, without_unseen
        p = self.panel()
        self.assertEqual(off_screen(p), ['Janet'])
        shot = without_unseen(p)
        self.assertNotIn('Janet', shot['visual_start'] + shot['visual_end'] + shot['motion_prompt'])
        self.assertEqual(shot['motion_prompt'], '2.0s→2.8s: Netman folds.\n2.8s→4.0s: Netman collapses.')

    def test_their_moves_leave_every_form_of_beat(self):
        from lib.animation.prompt_builder import without_unseen
        beats = lambda motion: without_unseen(self.panel(motion_prompt=motion))['motion_prompt']
        self.assertEqual(beats('[0s]→[2.2s]: Netman turns 15°. CONCURRENT: Janet head shakes 7°, right hand aims.\n'
                               '[2.2s]→[4s]: Janet lowers her arm. CONCURRENT: Netman tilts toward Janet.\n[4s]→5s: Janet settles.'),
                         '[0s]→[2.2s]: Netman turns 15°.\n[2.2s]→[4s]: Netman tilts toward Janet.')
        self.assertEqual(beats('0s Netman: standing. 0s Janet: seated. [0s]→[1s]: Netman steps. CONCURRENT: Janet nods. '
                               '[1s]→[2s]: Netman stops.'), '0s Netman: standing.\n[0s]→[1s]: Netman steps.\n[1s]→[2s]: Netman stops.')
        self.assertEqual(beats('0s→1s: Janet and Netman rise.'), '0s→1s: Janet and Netman rise.')

    def test_neither_the_intent_nor_the_camera_nor_the_context_calls_them_in(self):
        from lib.animation.prompt_builder import without_unseen
        shot = without_unseen(self.panel(
            motion_intent='Janet lowers the club while the dogs lick their muzzles', lights_and_camera='CU, 50mm, rack focus from '
            'the dogs to Janet below, locked off', visual_start='CU\nCONTEXT: Dogs at the cave, Janet below in the boat; Janet waits; cow aloft', visual_end=''))
        self.assertEqual(shot['motion_intent'], 'The dogs lick their muzzles')
        self.assertEqual(shot['lights_and_camera'], 'CU, 50mm, locked off')
        self.assertEqual(shot['visual_start'], 'CU\nCONTEXT: Dogs at the cave; cow aloft')

    def test_a_card_drawn_with_no_actor_to_wear_it_is_dropped(self):
        from lib.animation.prompt_builder import unlisted, without_unseen
        p = self.panel(references=['Netman', 'Scylla-Heads', 'Herd'], visual_start='MS\nNetman: standing, gaze:far-wall\n'
                       'Scylla-Heads: frame-right BG, gaze:Netman\nHerd: packed aboard')
        self.assertEqual(unlisted(p), ['Scylla-Heads'])
        self.assertNotIn('Scylla', without_unseen(p)['visual_start'])
        self.assertIn('Herd', without_unseen(p)['visual_start'])
        p['state']['actors'].append({'name': 'Scylla', 'in_frame': True, 'visual_ref': 'Scylla-Heads'})
        self.assertEqual(unlisted(p), [])

    def test_the_blocking_lets_them_walk_in(self):
        from lib.animation.prompt_builder import off_screen
        self.assertEqual(off_screen(self.panel(screen_directions=['Janet enters from the left'])), [])

    def test_walking_into_the_end_frame_still_enters(self):
        from lib.animation.prompt_builder import off_screen
        p = self.panel()
        p['visual_start'] = 'MS 36mm eye-level\nNetman: standing'
        self.assertEqual(off_screen(p), [])
