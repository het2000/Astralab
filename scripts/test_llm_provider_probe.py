"""Offline HTTP fixtures only; no keys and no live API requests."""
import io
import json
import unittest
import urllib.error
from email.message import Message
from llm_provider_probe import probe, retry_delay, GROQ_MODEL


class ProbeTests(unittest.TestCase):
    def run_fixture(self, provider, statuses, headers=None, body=b'{}', model=''):
        calls, pauses = [], []
        def opener(request, timeout):
            calls.append((request, timeout))
            status = statuses[min(len(calls)-1, len(statuses)-1)]
            if status != 200:
                h = Message()
                for k, v in (headers or {}).items(): h[k] = v
                raise urllib.error.HTTPError(request.full_url, status, 'mock', h, io.BytesIO(body))
            return io.BytesIO(json.dumps({'choices':[{}]} if provider == 'groq' else {'candidates':[{}]}).encode())
        try:
            probe(provider, 'FAKE_TEST_ONLY', model, opener=opener, sleep=pauses.append)
            error = None
        except RuntimeError as e:
            error = str(e)
        return calls, pauses, error

    def test_preferred_model(self):
        calls, _, error = self.run_fixture('groq', [200])
        self.assertIsNone(error)
        self.assertEqual(json.loads(calls[0][0].data)['model'], GROQ_MODEL)
        self.assertEqual(calls[0][1], 30)

    def test_gemini_independent_key_header(self):
        calls, _, error = self.run_fixture('gemini', [503, 200], model='fixture-model')
        self.assertIsNone(error)
        self.assertIn('X-goog-api-key', calls[0][0].headers)
        self.assertNotIn('Authorization', calls[0][0].headers)

    def test_auth_invalid_requests_never_retried(self):
        for status in [400, 401, 402, 403, 404, 422]:
            calls, pauses, error = self.run_fixture('groq', [status])
            self.assertEqual(len(calls), 1)
            self.assertEqual(pauses, [])
            self.assertNotIn('FAKE_TEST_ONLY', error)

    def test_transient_three_attempt_cap(self):
        for status in [429, 500, 502, 503, 504]:
            calls, pauses, error = self.run_fixture('gemini', [status], model='fixture-model')
            self.assertEqual(len(calls), 3)
            self.assertEqual(pauses, [1, 2])
            self.assertIn(str(status), error)

    def test_retry_after_and_long_hint(self):
        calls, pauses, error = self.run_fixture('groq', [429, 200], {'Retry-After':'4'})
        self.assertEqual(pauses, [4])
        calls, pauses, error = self.run_fixture('groq', [429], {'Retry-After':'60'})
        self.assertEqual(len(calls), 1)
        self.assertEqual(pauses, [])

    def test_date_and_retry_info(self):
        self.assertEqual(retry_delay({'Retry-After':'Thu, 01 Jan 1970 00:00:05 GMT'}, b'{}', 0, now=1), 4)
        body = json.dumps({'error':{'details':[{'@type':'type.googleapis.com/google.rpc.RetryInfo','retryDelay':'5s'}]}})
        self.assertEqual(retry_delay({}, body, 0), 5)

    def test_network_no_retry(self):
        calls = []
        def opener(*args, **kwargs):
            calls.append(1)
            raise urllib.error.URLError('FAKE_TEST_ONLY')
        with self.assertRaisesRegex(RuntimeError, '^Provider network/timeout failure; no retry$'):
            probe('groq', 'FAKE_TEST_ONLY', opener=opener)
        self.assertEqual(len(calls), 1)

    def test_gemini_model_required(self):
        with self.assertRaises(ValueError): probe('gemini', 'FAKE_TEST_ONLY')


if __name__ == '__main__': unittest.main(verbosity=2)
