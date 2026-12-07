import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from douyin_dl import download

BODY = bytes(range(256)) * 64      # 16 KiB


class Handler(BaseHTTPRequestHandler):
    honor_range = True
    drop_after = None
    html = False

    def do_GET(self):
        if self.path != "/video.mp4":
            self.send_response(404)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if Handler.html:
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", "21")
            self.end_headers()
            self.wfile.write(b"<html>verification</html>")
            return
        data, start = BODY, 0
        requested = self.headers.get("Range")
        if requested and Handler.honor_range:
            start = int(requested.split("=", 1)[1].split("-", 1)[0])
            if start >= len(BODY):
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{len(BODY)}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{len(BODY) - 1}/{len(BODY)}")
            data = BODY[start:]
        else:
            self.send_response(200)
        self.send_header("Content-Type", "video/mp4")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if Handler.drop_after is not None:
            data = data[:Handler.drop_after]
        try:
            self.wfile.write(data)
        except OSError:
            pass

    def log_message(self, *args):
        pass


class TestDownload(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_address[1]}/video.mp4"
        cls.missing = cls.url.replace("video.mp4", "missing.mp4")

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        Handler.honor_range, Handler.drop_after, Handler.html = True, None, False
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.dest = Path(self.folder.name) / "clip.mp4"
        self.part = self.dest.with_name("clip.mp4.part")
        self.log = []

    def test_fetches_the_whole_file(self):
        seen = []
        size = download.download([self.url], self.dest, progress=lambda done, total: seen.append((done, total)),
                                 log=self.log.append)
        self.assertEqual((size, self.dest.read_bytes()), (len(BODY), BODY))
        self.assertEqual(seen[-1], (len(BODY), len(BODY)))
        self.assertFalse(self.part.exists())

    def test_resumes_what_an_earlier_run_left(self):
        self.part.write_bytes(BODY[:4000])
        size = download.download([self.url], self.dest, log=self.log.append)
        self.assertEqual((size, self.dest.read_bytes()), (len(BODY), BODY))
        self.assertTrue(any("Resuming" in line for line in self.log))

    def test_a_finished_part_file_is_adopted(self):
        self.part.write_bytes(BODY)
        self.assertEqual(download.download([self.url], self.dest), len(BODY))
        self.assertEqual(self.dest.read_bytes(), BODY)

    def test_starts_over_when_the_server_ignores_the_range(self):
        Handler.honor_range = False
        self.part.write_bytes(BODY[:4000])
        download.download([self.url], self.dest, log=self.log.append)
        self.assertEqual(self.dest.read_bytes(), BODY)
        self.assertTrue(any("starting over" in line for line in self.log))

    def test_a_cut_off_download_is_an_error_and_leaves_the_rest_for_next_time(self):
        Handler.drop_after = 6000
        with self.assertRaises(download.DownloadError) as caught:
            download.download([self.url], self.dest, retries=1)
        self.assertIn("closed early", str(caught.exception))
        self.assertEqual(self.part.read_bytes(), BODY[:6000])
        self.assertFalse(self.dest.exists())
        Handler.drop_after = None
        download.download([self.url], self.dest, log=self.log.append)
        self.assertEqual(self.dest.read_bytes(), BODY)
        self.assertFalse(self.part.exists())

    def test_the_next_mirror_is_tried_when_one_fails(self):
        size = download.download([self.missing, self.url], self.dest, log=self.log.append)
        self.assertEqual((size, self.dest.read_bytes()), (len(BODY), BODY))
        self.assertTrue(any("HTTP 404" in line for line in self.log))

    def test_giving_up(self):
        with self.assertRaises(download.DownloadError) as caught:
            download.download([self.missing], self.dest, retries=2)
        self.assertIn("HTTP 404", str(caught.exception))
        self.assertFalse(self.dest.exists())

    def test_a_web_page_is_not_saved_as_the_video(self):
        Handler.html = True
        with self.assertRaises(download.DownloadError) as caught:
            download.download([self.url], self.dest, retries=1)
        self.assertIn("instead of media", str(caught.exception))
        self.assertFalse(self.dest.exists())

    def test_size_of_asks_for_one_byte(self):
        self.assertEqual(download.size_of(self.url), len(BODY))
        with self.assertRaises(download.urllib.error.HTTPError):
            download.size_of(self.missing, timeout=5)


class TestHelpers(unittest.TestCase):
    def test_content_range_gives_the_full_size(self):
        self.assertEqual(download._total_of("bytes 100-999/7750167"), 7750167)
        self.assertEqual(download._total_of("bytes 0-0/*"), None)
        self.assertEqual(download._total_of(None), None)


if __name__ == "__main__":
    unittest.main()
