import unittest

from douyin_dl import quality

PLAY = "https://www.douyin.com/aweme/v1/play/?video_id=v0200fg10000abc&ratio=default&line=0"


def gear(name, format_, h265, width, height, bitrate, size, url):
    return {"gear_name": name, "format": format_, "is_h265": h265, "bit_rate": bitrate,
            "play_addr": {"width": width, "height": height, "data_size": size, "url_list": [url]}}


def detail(*gears, width=1920, height=1080):
    return {"aweme_id": "7126745726494821640", "video": {
        "width": width, "height": height, "duration": 13934,
        "play_addr": {"uri": "v0200fg10000abc", "url_list": ["https://cdn.example/default"]},
        "bit_rate": list(gears)}}


class FourK:
    """What Douyin listed for a 4K post whose `ratio=default` file was 720p."""
    all = (
        gear("adapt_lowest_4_1", "mp4", 1, 3840, 2160, 2937531, 22778350, "https://cdn.example/4k"),
        gear("adapt_lowest_4_1", "dash", 1, 3840, 2160, 2887464, 22389756, "https://cdn.example/4k-dash"),
        gear("normal_1080_0", "mp4", 0, 1920, 1080, 1906627, 14784469, "https://cdn.example/1080"),
        gear("normal_720_0", "mp4", 0, 1280, 720, 1372391, 10641870, "https://cdn.example/720"),
    )


class TestOptions(unittest.TestCase):
    def test_the_source_comes_first_then_each_transcode(self):
        found = quality.options(detail(*FourK.all, width=3840, height=2160))
        self.assertEqual(found[0].urls, [PLAY])
        self.assertEqual([option.gear for option in found[1:]], ["adapt_lowest_4_1", "normal_1080_0", "normal_720_0"])

    def test_dash_streams_are_left_out(self):
        self.assertNotIn("https://cdn.example/4k-dash", [option.urls[0] for option in quality.options(detail(*FourK.all))])

    def test_the_same_file_listed_twice_is_listed_once(self):
        found = quality.options(detail(FourK.all[2], FourK.all[2]))
        self.assertEqual(len(found), 2)

    def test_the_resolution_class_follows_douyins_names(self):
        found = quality.options(detail(FourK.all[0], gear("normal_540_0", "mp4", 0, 1024, 576, 1, 1, "https://cdn.example/540")))
        self.assertEqual([option.resolution_class for option in found[1:]], [2160, 540])

    def test_without_a_ladder_the_plain_address_is_used(self):
        bare = {"video": {"play_addr": {"uri": "v0200", "width": 720, "height": 1280, "url_list": ["https://cdn.example/only"]}}}
        found = quality.options(bare)
        self.assertEqual([option.kind for option in found], [quality.SOURCE, quality.TRANSCODE])

    def test_labels_say_what_the_file_is(self):
        source, top = quality.options(detail(*FourK.all))[0:2]
        source.width, source.height, source.codec, source.bitrate = 1280, 720, "h264", 1372391
        self.assertEqual(source.label, "source upload, H.264 1280x720, 1.37 Mbps")
        self.assertEqual(top.label, "2160p HEVC 3840x2160, 2.94 Mbps")
        self.assertIn("could not be read", quality.Option(quality.SOURCE, [PLAY]).label)


class TestBest(unittest.TestCase):
    def setUp(self):
        self.found = quality.options(detail(*FourK.all))
        self.source = self.found[0]

    def test_an_upload_at_least_as_sharp_wins(self):
        self.source.width, self.source.height = 3840, 2160
        self.assertIs(quality.best(self.found), self.source)

    def test_a_sharper_transcode_wins_over_a_small_upload(self):
        self.source.width, self.source.height = 1280, 720
        self.assertEqual(quality.best(self.found).urls, ["https://cdn.example/4k"])

    def test_on_equal_resolution_the_upload_wins_however_few_bits_it_has(self):
        # A transcode is made from the upload; extra bits cannot add what it never had.
        self.source.width, self.source.height, self.source.bitrate = 3840, 2160, 500000
        self.assertIs(quality.best(self.found), self.source)

    def test_a_sharper_upload_beats_every_transcode(self):
        small = quality.options(detail(gear("normal_1080_0", "mp4", 0, 1920, 1080, 1906627, 14784469, "https://cdn.example/1080")))
        small[0].width, small[0].height = 3840, 2160
        self.assertIs(quality.best(small), small[0])

    def test_an_unreadable_upload_is_taken_only_when_it_is_far_larger(self):
        self.source.size = 10641870
        self.assertEqual(quality.best(self.found).urls, ["https://cdn.example/4k"])
        self.source.size = 77501670
        self.assertIs(quality.best(self.found), self.source)

    def test_without_an_upload_the_sharpest_transcode_is_taken(self):
        self.assertEqual(quality.best(self.found[1:]).urls, ["https://cdn.example/4k"])

    def test_nothing_to_download(self):
        with self.assertRaises(ValueError):
            quality.best([])


class TestSelect(unittest.TestCase):
    def setUp(self):
        self.found = quality.options(detail(*FourK.all))
        self.source = self.found[0]

    def test_best(self):
        self.source.width, self.source.height = 1280, 720
        self.assertEqual(quality.select(self.found, "best").urls, ["https://cdn.example/4k"])

    def test_a_format_excludes_an_upload_in_another_one(self):
        self.source.width, self.source.height, self.source.codec = 3840, 2160, "hevc"
        self.assertEqual(quality.select(self.found, "h264").urls, ["https://cdn.example/1080"])
        self.assertEqual(quality.select(self.found, "hevc").urls, [PLAY])

    def test_a_format_includes_an_upload_in_that_format(self):
        self.source.width, self.source.height, self.source.codec = 1920, 1080, "h264"
        self.assertIs(quality.select(self.found, "h264"), self.source)

    def test_by_resolution(self):
        self.assertEqual(quality.select(self.found, "720p").urls, ["https://cdn.example/720"])
        self.assertEqual(quality.select(self.found, "2160p").urls, ["https://cdn.example/4k"])

    def test_what_is_not_offered_is_an_error_not_a_substitute(self):
        self.source.width, self.source.height = 1280, 720
        with self.assertRaises(ValueError):
            quality.select(self.found, "1440p")

    def test_lowest(self):
        self.assertEqual(quality.select(self.found, "lowest").urls, ["https://cdn.example/720"])


if __name__ == "__main__":
    unittest.main()
