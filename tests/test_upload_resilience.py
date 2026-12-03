import unittest

from pipeline import publish_yt


class _Status:
    def __init__(self, fraction):
        self._fraction = fraction

    def progress(self):
        return self._fraction


class FakeRequest:
    """Mimics a resumable insert: next_chunk() raises, then finishes."""

    def __init__(self, failures):
        self.failures = list(failures)
        self.calls = 0

    def next_chunk(self):
        self.calls += 1
        if self.failures:
            raise self.failures.pop(0)
        if self.calls == 1:
            return _Status(0.5), None
        return None, {"id": "vid123"}


class UploadRetryTests(unittest.TestCase):
    def setUp(self):
        self._sleep = publish_yt.time.sleep
        publish_yt.time.sleep = lambda _s: None

    def tearDown(self):
        publish_yt.time.sleep = self._sleep

    def test_resumes_after_transient_connection_error(self):
        request = FakeRequest([ConnectionResetError("peer reset")])
        resp = publish_yt._insert_resumable(request)
        self.assertEqual(resp["id"], "vid123")

    def test_retries_repeated_transient_errors(self):
        request = FakeRequest([ConnectionResetError("a"), TimeoutError("b")])
        self.assertEqual(publish_yt._insert_resumable(request)["id"], "vid123")

    def test_does_not_retry_permanent_quota_error(self):
        class QuotaError(Exception):
            pass

        err = QuotaError("quota exceeded")
        err.resp = {"status": 403}
        request = FakeRequest([err])
        with self.assertRaises(QuotaError):
            publish_yt._insert_resumable(request)

    def test_classifies_http_status(self):
        err = Exception("boom")
        err.resp = {"status": 503}
        self.assertTrue(publish_yt._upload_retriable(err))
        err.resp = {"status": 400}
        self.assertFalse(publish_yt._upload_retriable(err))

    def test_wrapped_socket_error_is_retriable(self):
        err = RuntimeError("upload failed")
        err.__cause__ = ConnectionResetError("reset")
        self.assertTrue(publish_yt._upload_retriable(err))

    def test_upload_uses_chunked_resumable_transfer(self):
        # chunksize=-1 sends the file in one request, so a blip loses everything.
        self.assertNotEqual(publish_yt._UPLOAD_CHUNK, -1)
        self.assertEqual(publish_yt._UPLOAD_CHUNK % (256 * 1024), 0)


if __name__ == "__main__":
    unittest.main()
