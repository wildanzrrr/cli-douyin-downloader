import struct
import unittest

from douyin_dl import mp4


def box(kind, payload):
    kind = kind if isinstance(kind, bytes) else kind.encode("latin1")
    return struct.pack(">I4s", 8 + len(payload), kind) + payload


def video_track(width, height, form, timescale, duration):
    tkhd = box("tkhd", b"\x00" * 72 + struct.pack(">II", width << 16, height << 16))
    mdhd = box("mdhd", b"\x00" * 12 + struct.pack(">II", timescale, duration))
    hdlr = box("hdlr", b"\x00" * 8 + b"vide")
    stsd = box("stsd", b"\x00" * 8 + box(form, b"\x00" * 24 + struct.pack(">HH", width, height)))
    return box("trak", tkhd + box("mdia", mdhd + hdlr + box("minf", box("stbl", stsd))))


def header(width=1920, height=1080, form=b"hvc1", timescale=30000, duration=417900):
    return box("moov", video_track(width, height, form, timescale, duration))


def facts_of(moov_box):
    return mp4._facts(moov_box[8:])


class FakeMedia:
    """Stands in for `range_get`: serves slices of a file held in memory."""

    def __init__(self, data):
        self.data = data
        self.requests = []

    def range_get(self, url, first, last, timeout):
        self.requests.append((first, last))
        return self.data[first:last + 1], len(self.data), "https://cdn.example/final"


class TestHeader(unittest.TestCase):
    def test_reads_the_video_track(self):
        facts = facts_of(header(width=3840, height=2160, form=b"avc1", timescale=1000, duration=62034))
        self.assertEqual((facts.width, facts.height, facts.codec), (3840, 2160, "h264"))
        self.assertAlmostEqual(facts.duration, 62.034)

    def test_handles_the_long_version_1_boxes(self):
        mdhd = box("mdhd", b"\x01\x00\x00\x00" + b"\x00" * 16 + struct.pack(">I", 90000) +
                   struct.pack(">Q", 90000 * 30))
        hdlr = box("hdlr", b"\x00" * 8 + b"vide")
        stsd = box("stsd", b"\x00" * 8 + box(b"hev1", b"\x00" * 28))
        tkhd = box("tkhd", b"\x01\x00\x00\x00" + b"\x00" * 88 + struct.pack(">II", 1080 << 16, 1920 << 16))
        trak = box("trak", tkhd + box("mdia", mdhd + hdlr + box("minf", box("stbl", stsd))))
        facts = facts_of(box("moov", trak))
        self.assertEqual((facts.width, facts.height, facts.codec), (1080, 1920, "hevc"))
        self.assertAlmostEqual(facts.duration, 30.0)

    def test_an_audio_track_does_not_pose_as_the_video(self):
        audio = box("trak", box("tkhd", b"\x00" * 80) + box("mdia",
                    box("mdhd", b"\x00" * 12 + struct.pack(">II", 48000, 480000)) +
                    box("hdlr", b"\x00" * 8 + b"soun") + box("minf", box("stbl", box("stsd", b"\x00" * 8 + box(b"mp4a", b"\x00" * 28)))))) 
        video = video_track(720, 1280, b"avc1", 30000, 900000)
        facts = facts_of(box("moov", audio + video))
        self.assertEqual((facts.width, facts.height, facts.codec), (720, 1280, "h264"))
        self.assertAlmostEqual(facts.duration, 30.0)

    def test_says_nothing_without_a_video_track(self):
        self.assertIsNone(facts_of(box("moov", box("mvhd", b"\x00" * 100))))


class TestLocate(unittest.TestCase):
    def setUp(self):
        self.ftyp = box(b"ftyp", b"isom\x00\x00\x02\x00isom")
        self.header = header()
        self.media = b"\x11" * (mp4._HEAD + 5000)
        self.head = mp4._HEAD + 8    # the head Douyin would serve, cut inside the next box

    def test_at_the_front_of_a_re_encoded_file(self):
        data = self.ftyp + self.header + box(b"mdat", self.media)
        found = mp4._moov_at_front(data[:self.head])
        self.assertEqual(found[0], "moov")
        self.assertEqual(mp4._facts(mp4._inside(data, found)).codec, "hevc")

    def test_at_the_end_of_an_untouched_upload(self):
        data = self.ftyp + box(b"free", b"") + box(b"mdat", b"zzmoovzz" + self.media) + self.header
        self.assertIsNone(mp4._moov_at_front(data[:self.head]))
        found = mp4._moov_at_end(data)
        self.assertEqual(found[0], "moov")
        self.assertEqual(mp4._facts(mp4._inside(data, found)).codec, "hevc")

    def test_a_header_larger_than_the_head_is_still_located(self):
        data = self.ftyp + header(duration=1) + box(b"huge", b"\x00" * 200) + box(b"mdat", self.media)
        found = mp4._moov_at_front(data[:len(self.ftyp) + 8])
        self.assertIsNotNone(found)
        self.assertGreater(found[1] + found[2], len(self.ftyp) + 8)


class TestMeasure(unittest.TestCase):
    def measure(self, data):
        fake = FakeMedia(data)
        original = mp4.range_get
        mp4.range_get = fake.range_get
        try:
            return mp4.measure("https://www.douyin.com/aweme/v1/play/?video_id=x&ratio=default"), fake
        finally:
            mp4.range_get = original

    def test_header_at_the_front_needs_one_request(self):
        media = b"\x22" * 90000
        data = box(b"ftyp", b"isom") + header() + box(b"mdat", media)
        (size, facts), fake = self.measure(data)
        self.assertEqual((size, facts.codec, facts.width, facts.height), (len(data), "hevc", 1920, 1080))
        self.assertEqual(len(fake.requests), 1)

    def test_header_at_the_end_needs_two(self):
        media = b"\x22" * 90000
        data = box(b"ftyp", b"isom") + box(b"mdat", media) + header()
        (size, facts), fake = self.measure(data)
        self.assertEqual((size, facts.codec), (len(data), "hevc"))
        self.assertEqual(len(fake.requests), 2)

    def test_a_web_page_is_not_read_as_video(self):
        page = b"<!doctype html><html>blocked</html>"
        (size, facts), _ = self.measure(page)
        self.assertEqual((size, facts), (len(page), None))

    def test_transport_trouble_is_not_an_exception(self):
        def refuse(url, first, last, timeout):
            raise ConnectionResetError()
        original = mp4.range_get
        mp4.range_get = refuse
        try:
            self.assertEqual(mp4.measure("https://cdn.example/x"), (None, None))
        finally:
            mp4.range_get = original


if __name__ == "__main__":
    unittest.main()
