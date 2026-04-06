"""VOICE_TRACK=1: clips shot to recorded lines."""
import io
import json
import os
import stat
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from pydub import AudioSegment
from pydub.generators import Sine

from lib.animation.prompt_builder import build_video_prompt
from lib.animation.public_link import _serve, link_name, public_links
from lib.animation.voice_track import TrackError, recording, voiced_to_track
from lib.animation.voices import resolve_voice
from lib.llm.openrouter import _payload_key, build_video_payload
from tests.animation.test_grok_openrouter_animation import Harness
from tests.support import StubLLM

WAN = 'alibaba/wan-3.0'
INFO = {'Jack': {'name': 'Jack', 'type': 'Character', 'visual_desc': 'a man of 30'}}
PANEL = {'panel_index': 2, 'duration': 4, 'visual_start': 'MS 35mm\nJack: standing, gaze:street', 'voiceover': 'He looked up.',
         'state': {'actors': [{'name': 'Jack', 'in_frame': True}]},
         'dialogue': 'Voice (m, off-screen, from the roof): Hey!\nJack (m): (laughs)\nJack (m): Who is it?'}


def record(root: Path, stem: str, seconds: float) -> None:
    """A tone with half a second of silence at each end."""
    lines = root / 'voiceover/lines'
    lines.mkdir(parents=True, exist_ok=True)
    quiet = AudioSegment.silent(500, frame_rate=44100)
    (quiet + Sine(300).to_audio_segment(seconds * 1000).apply_gain(-6) + quiet).export(lines / f'{stem}.wav', format='wav')


class TrackTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def track(self, panel=PANEL, fit=lambda s: min(s, 10)):
        return voiced_to_track(panel, 1, self.root, fit, 6, INFO)

    def test_the_lines_sound_at_the_seconds_the_prompt_names(self):
        record(self.root, '01_002_1', 1)
        record(self.root, '01_002_2J', 1)
        panel, track = self.track()
        (a, b, *_), (c, d, *_) = panel['track_windows']
        self.assertEqual([w[2:] for w in panel['track_windows']], [('Voice', 'Hey!', False), ('Jack', 'Who is it?', True)])
        sound = AudioSegment.from_file(track)
        self.assertAlmostEqual(sound.duration_seconds, 4, delta=0.1)
        for start, end in ((a, b), (c, d)):
            self.assertGreater(sound[(start + 0.1) * 1000:(end - 0.1) * 1000].dBFS, -20)
        self.assertLess(sound[(b + 0.1) * 1000:(c - 0.1) * 1000].dBFS, -50)

        prompt = build_video_prompt(panel, [], resolve_voice(panel, [], INFO), 4)
        self.assertIn('Jack, lips moving: "Who is it?"', prompt)
        self.assertIn('Voice, heard, not seen speaking: "Hey!" No lips in frame move.', prompt)
        self.assertIn('(Jack)', prompt)
        self.assertNotIn('He looked up', prompt)

    def test_speech_lengthens_the_clip_up_to_what_the_model_makes(self):
        for stem in ('01_002_1', '01_002_2'):
            record(self.root, stem, 3)
        self.assertEqual(self.track()[0]['duration'], 8)
        with self.assertRaisesRegex(TrackError, 'split the panel'):
            self.track(fit=lambda s: min(s, 6))

    def test_a_line_not_recorded_is_named(self):
        record(self.root, '01_002_1', 1)
        record(self.root, '01_002_20', 1)  # another line's number
        with self.assertRaisesRegex(TrackError, r'01_002_2: Jack: “Who is it\?”'):
            self.track()
        self.assertIsNone(recording(self.root / 'voiceover/lines', '01_002_2'))

    def test_a_panel_nobody_speaks_in_has_no_track(self):
        panel, track = self.track({**PANEL, 'dialogue': ''})
        self.assertIsNone(track)
        self.assertEqual(panel['voiceover'], '')


class PayloadTests(unittest.TestCase):
    def payload(self, host, name='a.mp3'):
        return build_video_payload('p', 'data:image/png;base64,AA', model=WAN, reference_audio=f'https://{host}/{name}')

    def test_the_track_is_the_last_reference(self):
        refs = self.payload('x.ngrok.app')['input_references']
        self.assertEqual([r['type'] for r in refs], ['image_url', 'audio_url'])

    def test_a_paid_job_is_known_again_under_a_new_link(self):
        self.assertEqual(_payload_key(self.payload('one.app')), _payload_key(self.payload('two.app')))
        self.assertNotEqual(_payload_key(self.payload('one.app')), _payload_key(self.payload('one.app', 'b.mp3')))


class LinkTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name) / 'clip.mp3'
        self.file.write_bytes(b'sound')
        self.ngrok = Path(tmp.name) / 'ngrok'

    def fake_ngrok(self, body):
        self.ngrok.write_text(f'#!/bin/sh\n{body}\n')
        self.ngrok.chmod(self.ngrok.stat().st_mode | stat.S_IXUSR)
        return mock.patch.dict(os.environ, AI_NGROK=str(self.ngrok))

    def test_only_the_named_files_are_served(self):
        server = _serve({'k.mp3': b'sound'})
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f'http://127.0.0.1:{server.server_port}'
        self.assertEqual(urllib.request.urlopen(f'{base}/k.mp3').read(), b'sound')
        for other in ('/', '/../clip.mp3', '/etc/passwd'):
            with self.assertRaises(urllib.error.HTTPError):
                urllib.request.urlopen(base + other)

    def test_the_tunnel_lives_as_long_as_the_block(self):
        pid = self.file.with_name('pid')
        with self.fake_ngrok(f'echo $$ > {pid}; echo \'{{"msg":"started tunnel","url":"https://t.app"}}\'; exec sleep 60'), \
                public_links([self.file]) as links:
            self.assertEqual(links, {self.file: f'https://t.app/{link_name(self.file)}'})
            os.kill(int(pid.read_text()), 0)  # alive
        with self.assertRaises(ProcessLookupError):
            os.kill(int(pid.read_text()), 0)

    def test_what_ngrok_says_is_told(self):
        with self.fake_ngrok('printf "ERROR:  agent version 3.22 is too old\\nERROR:\\n"; exit 1'), \
                self.assertRaisesRegex(RuntimeError, 'no link: agent version 3.22 is too old\n'):
            with public_links([self.file]):
                pass

    def test_no_file_opens_nothing(self):
        with mock.patch('lib.animation.public_link.subprocess.Popen') as started, public_links([]) as links:
            self.assertEqual(links, {})
        started.assert_not_called()


class ShootTests(Harness):
    def setUp(self):
        super().setUp()
        self.project.output_dir = self.root

    def shoot(self, llm, model=WAN):
        from lib.animation.grok_openrouter import GrokOpenRouterAnimator
        with mock.patch.dict(os.environ, VOICE_TRACK='1'):
            animator = GrokOpenRouterAnimator(api_key='k', model=model, project=self.project, llm=llm, dry=False)
        self.panels_dir.mkdir(exist_ok=True)
        from PIL import Image
        buf = io.BytesIO()
        Image.new('RGB', (32, 18)).save(buf, 'PNG')
        (self.panels_dir / '001_01_static.png').write_bytes(buf.getvalue())
        meta = self.root / 'animation_metadata.json'
        meta.write_text(json.dumps(self.metadata))
        animator.run_all(meta, self.panels_dir, self.out_dir)

    def test_a_clip_goes_out_with_its_track(self):
        from contextlib import contextmanager
        record(self.project.output_dir, '01_001_1', 1)

        @contextmanager
        def links(files):
            yield {f: f'https://t.app/{f.name}' for f in files}

        llm = StubLLM()
        llm.generate_video = mock.Mock(return_value=b'mp4')
        with mock.patch('lib.animation.grok_openrouter.public_links', links):
            self.shoot(llm)
        sent = llm.generate_video.call_args.kwargs
        self.assertEqual(sent['reference_audio'], 'https://t.app/clip_01_001.mp3')
        self.assertIn('Audio 1 is the finished dialogue track', sent['prompt'])
        self.assertIn('Image 1', sent['prompt'])
        self.assertNotIn('<IMAGE_', sent['prompt'])

    def test_a_silent_clip_counts_its_references_the_same_way(self):
        for p in self.metadata['scenes'][0]['panels']:
            p['dialogue'] = ''
        llm = StubLLM()
        llm.generate_video = mock.Mock(return_value=b'mp4')
        self.shoot(llm)
        prompt = llm.generate_video.call_args.kwargs['prompt']
        self.assertIn('Image 1', prompt)
        self.assertNotIn('<IMAGE_', prompt)

    def test_nothing_is_shot_without_the_recordings_or_by_a_model_that_speaks_by_itself(self):
        llm = StubLLM()
        llm.generate_video = mock.Mock()
        with self.assertRaisesRegex(RuntimeError, '01_001_1: Groom: “You came.”'):
            self.shoot(llm)
        with self.assertRaisesRegex(RuntimeError, WAN):
            self.shoot(llm, 'x-ai/grok-imagine-video-1.5')
        llm.generate_video.assert_not_called()
