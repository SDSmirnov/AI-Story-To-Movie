"""Openrouter video jobs behavior."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock
import requests
import lib.llm.base as base_mod
import lib.llm.openrouter as or_mod
from lib.llm.openrouter import OpenRouterLLM


class _Resp:
    def __init__(self, payload=None, status=200, content=b''):
        self._payload, self.status_code, self.content, self.text = payload, status, content, 'body'

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f'{self.status_code} Server Error', response=self)

    def json(self):
        return self._payload


DROPPED = requests.ConnectionError('Connection aborted: RemoteDisconnected')
DONE = _Resp({'status': 'completed', 'unsigned_urls': ['https://openrouter.ai/c']})


class VideoJobTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.job_file = Path(tmp.name) / 'clip_01_001.job.json'

    def _posted(self, gets=(), posts=None, prompt='p', timeout=900):
        """(video or the error, jobs submitted, polls made) of one run that keeps its job in job_file."""
        llm = OpenRouterLLM(api_key='sk-test', text_model='t', image_model='')
        job = {'id': 'j', 'polling_url': 'https://openrouter.ai/j', 'status': 'pending'}
        with mock.patch.object(or_mod.requests, 'post', side_effect=posts or [_Resp(job)]) as post, \
                mock.patch.object(or_mod.requests, 'get', side_effect=list(gets)) as get, \
                mock.patch.object(or_mod.time, 'sleep'), mock.patch.object(base_mod.time, 'sleep'):
            try:
                out = llm.generate_video(prompt, b'\x89PNG', poll_interval=0, timeout=timeout, job_file=self.job_file)
            except Exception as e:
                out = e
            return out, post.call_count, get.call_count

    def test_an_outage_longer_than_the_retries_does_not_lose_the_job(self):
        out = self._posted([DROPPED] * 8 + [DONE, requests.Timeout('read'), _Resp(content=b'mp4')])
        self.assertEqual(out, (b'mp4', 1, 11))

    def test_a_refused_poll_ends_at_once(self):
        out, _, polls = self._posted([_Resp(status=403)])
        self.assertIsInstance(out, requests.HTTPError)
        self.assertEqual(polls, 1)

    def test_a_bad_key_or_no_credits_while_polling_stops_the_run_and_keeps_the_job(self):
        for status in (401, 402):
            with self.assertRaises(SystemExit):
                self._posted([_Resp(status=status)])
            self.assertTrue(self.job_file.exists())

    def test_a_submit_whose_reply_was_lost_is_never_sent_again(self):
        for error in (DROPPED, requests.ReadTimeout('timed out')):
            out, sent, _ = self._posted(posts=[error, error])
            self.assertEqual(sent, 1)
            self.assertIn('may be running and paid for', str(out))
            self.assertFalse(self.job_file.exists())

    def test_a_submit_that_never_left_or_was_turned_down_is_sent_again(self):
        job = _Resp({'id': 'j', 'polling_url': 'u', 'status': 'pending'})
        for error in (requests.ConnectionError('NewConnectionError: [Errno 111] Connection refused'),
                      requests.ConnectTimeout('connect'), _Resp(status=503)):
            self.assertEqual(self._posted([DONE, _Resp(content=b'mp4')], posts=[error, job])[:2], (b'mp4', 2))
            self.job_file.unlink()

    def test_the_next_run_resumes_the_job_of_the_same_payload(self):
        out, _, _ = self._posted([_Resp({'status': 'in_progress'})], timeout=-1)
        self.assertIsInstance(out, TimeoutError)
        self.assertEqual(json.loads(self.job_file.read_text())['id'], 'j')
        self.assertEqual(self._posted([DONE, _Resp(content=b'mp4')]), (b'mp4', 0, 2))
        self.assertEqual(self._posted([DONE, _Resp(content=b'mp4')], prompt='another')[1], 1)

    def test_a_job_openrouter_no_longer_has_is_forgotten(self):
        self._posted([_Resp({'status': 'in_progress'})], timeout=-1)
        self.assertIsInstance(self._posted([_Resp(status=403)])[0], requests.HTTPError)
        self.assertTrue(self.job_file.exists())
        self.assertIsInstance(self._posted([_Resp(status=404)])[0], requests.HTTPError)
        self.assertFalse(self.job_file.exists())

    def test_another_payloads_job_does_not_outlive_a_refused_submit(self):
        """It would pass for the running job of the clip, and the failed take would go unlogged."""
        self._posted([_Resp({'status': 'in_progress'})], timeout=-1)
        self.assertIsInstance(self._posted(posts=[_Resp(status=400)], prompt='another')[0], requests.HTTPError)
        self.assertFalse(self.job_file.exists())

    def test_a_failed_or_unreadable_job_is_not_resumed(self):
        out, _, _ = self._posted([_Resp({'status': 'failed', 'error': 'moderation'})])
        self.assertIn('moderation', str(out))
        self.assertFalse(self.job_file.exists())
        self.job_file.write_text('{broken')
        self.assertEqual(self._posted([DONE, _Resp(content=b'mp4')])[1], 1)

    def _run(self, gets):
        llm = OpenRouterLLM(api_key='sk-test', text_model='t', image_model='')
        urls = []

        def fake_get(url, headers=None, timeout=None):
            urls.append((url, headers.get('Authorization')))
            return gets.pop(0)

        job = {'id': 'j', 'polling_url': 'https://openrouter.ai/api/v1/videos/j', 'status': 'pending'}
        with mock.patch.object(or_mod.requests, 'post', return_value=_Resp(job)), \
                mock.patch.object(or_mod.requests, 'get', side_effect=fake_get), \
                mock.patch.object(or_mod.time, 'sleep'), mock.patch.object(base_mod.time, 'sleep'):
            return llm.generate_video('p', b'\x89PNG', poll_interval=0), urls

    def test_transient_poll_error_does_not_lose_the_paid_job(self):
        content = 'https://openrouter.ai/api/v1/videos/j/content?index=0'
        video, urls = self._run([_Resp(status=502),
                                 _Resp({'status': 'completed', 'unsigned_urls': [content]}),
                                 _Resp(content=b'mp4')])
        self.assertEqual(video, b'mp4')
        # unsigned_urls are not presigned: the download carries the API key
        self.assertEqual(urls[-1], (content, 'Bearer sk-test'))

    def test_submit_error_keeps_the_body(self):
        llm = OpenRouterLLM(api_key='sk-test', text_model='t', image_model='')
        with mock.patch.object(or_mod.requests, 'post', return_value=_Resp(status=400)):
            with self.assertRaisesRegex(requests.HTTPError, 'body'):
                llm.generate_video('p', b'\x89PNG')
