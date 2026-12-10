"""Real HTTP regression checks for the optional browser-review media server."""
import functools
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import importlib.util
from pathlib import Path
import tempfile
import threading
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "ui_browser_check.py"
SPEC = importlib.util.spec_from_file_location("ui_browser_check", SCRIPT)
browser_check = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(browser_check)


class ByteRanges(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        root = Path(cls.directory.name)
        cls.payload = bytes(range(256)) * 400  # Exceeds the server's copy chunk.
        (root / "clip.webm").write_bytes(cls.payload)
        (root / "empty.webm").write_bytes(b"")
        cls.html = b"<!doctype html><h1>Report</h1>"
        (root / "index.html").write_bytes(cls.html)
        (root / "folder").mkdir()
        (root / "folder" / "index.html").write_bytes(cls.html)
        handler = functools.partial(browser_check.QuietHandler, directory=str(root))
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()
        cls.directory.cleanup()

    def request(self, path="/clip.webm", method="GET", **headers):
        connection = HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        try:
            connection.request(method, path, headers=headers)
            response = connection.getresponse()
            return response.status, dict(response.getheaders()), response.read()
        finally:
            connection.close()

    def test_full_files_html_directory_and_missing_path(self):
        for path, expected in (("/clip.webm", self.payload), ("/index.html", self.html),
                               ("/", self.html), ("/folder/", self.html), ("/empty.webm", b"")):
            with self.subTest(path=path):
                status, headers, body = self.request(path)
                self.assertEqual((status, body), (200, expected))
                self.assertEqual(int(headers["Content-Length"]), len(body))
                self.assertNotIn("Content-Range", headers)
        self.assertEqual(self.request("/folder")[0], 301)
        self.assertEqual(self.request("/missing.webm", Range="bytes=0-")[0], 404)

    def test_single_open_suffix_clamped_and_chunked_ranges(self):
        size = len(self.payload)
        cases = (("bytes=0-0", 0, 0), ("bytes=15-42", 15, 42),
                 ("bytes=8192-", 8192, size - 1), ("bytes=-17", size - 17, size - 1),
                 ("bytes=-999999", 0, size - 1), ("bytes=65530-999999", 65530, size - 1),
                 ("Bytes= 0-", 0, size - 1))
        for value, start, end in cases:
            with self.subTest(range=value):
                status, headers, body = self.request("/clip.webm?download=1", Range=value)
                self.assertEqual(status, 206)
                self.assertEqual(headers["Accept-Ranges"], "bytes")
                self.assertEqual(headers["Content-Range"], "bytes %d-%d/%d" % (start, end, size))
                self.assertEqual(int(headers["Content-Length"]), end - start + 1)
                self.assertEqual(headers["Content-Type"], "video/webm")
                self.assertEqual(body, self.payload[start:end + 1])

    def test_unsatisfiable_and_ignored_ranges(self):
        for value in ("bytes=%d-" % len(self.payload), "bytes=999999-", "bytes=-0"):
            with self.subTest(range=value):
                status, headers, body = self.request(Range=value)
                self.assertEqual((status, body), (416, b""))
                self.assertEqual(headers["Content-Length"], "0")
                self.assertEqual(headers["Content-Range"], "bytes */%d" % len(self.payload))
                self.assertEqual(headers["Accept-Ranges"], "bytes")
        for value in ("bytes=9-2", "bytes=-", "bytes=nope", "items=0-1", "bytes=0-1,4-5"):
            with self.subTest(range=value):
                status, headers, body = self.request(Range=value)
                self.assertEqual((status, body), (200, self.payload))
                self.assertNotIn("Content-Range", headers)
        self.assertEqual(self.request("/empty.webm", Range="bytes=0-")[::2], (200, b""))

    def test_head_and_conditional_requests_keep_standard_semantics(self):
        for value in ("bytes=0-1", "bytes=999999-"):
            status, headers, body = self.request(method="HEAD", Range=value)
            self.assertEqual((status, body), (200, b""))
            self.assertEqual(int(headers["Content-Length"]), len(self.payload))
            self.assertEqual(headers["Accept-Ranges"], "bytes")
            self.assertNotIn("Content-Range", headers)
        modified = self.request()[1]["Last-Modified"]
        status, _headers, body = self.request(**{"Range": "bytes=0-1", "If-Modified-Since": modified})
        self.assertEqual((status, body), (304, b""))
        self.assertEqual(self.request(**{"Range": "bytes=0-1", "If-Range": modified})[::2],
                         (206, self.payload[:2]))
        for old_validator in ('"unknown-tag"', "Wed, 01 Jan 2020 00:00:00 GMT"):
            self.assertEqual(self.request(**{"Range": "bytes=0-1", "If-Range": old_validator})[::2],
                             (200, self.payload))


if __name__ == "__main__":
    unittest.main()
