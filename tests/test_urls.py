import unittest
from unittest import mock

from douyin_dl import urls

VIDEO = "https://www.douyin.com/video/7126745726494821640"
SHORT = "https://v.douyin.com/Ean-LgbPdn0"
SHARED_TEXT = ("7.89 复制打开抖音，看看【洪世贤小号的作品】害怕你的眼泪没人为你抹去。 "
               "https://v.douyin.com/Ean-LgbPdn0 a@N.JV 05/23 oDu:/ 来抖音发现更多创作者")


class TestExtractLinks(unittest.TestCase):
    def test_finds_the_link_in_pasted_share_text(self):
        self.assertEqual(urls.extract_links(SHARED_TEXT), [SHORT])

    def test_accepts_a_link_without_the_scheme(self):
        self.assertEqual(urls.extract_links("v.douyin.com/Ean-LgbPdn0"), [SHORT])

    def test_leaves_surrounding_punctuation_out(self):
        self.assertEqual(urls.extract_links("看这个(https://v.douyin.com/Ean-LgbPdn0/)。"),
                         [SHORT + "/"])

    def test_every_link_once(self):
        self.assertEqual(urls.extract_links(f"{VIDEO} {SHORT} {VIDEO}"), [VIDEO, SHORT])

    def test_nothing_when_there_is_no_douyin_link(self):
        self.assertEqual(urls.extract_links("https://www.youtube.com/watch?v=x"), [])


class TestIdIn(unittest.TestCase):
    def test_each_place_the_id_appears(self):
        for link in (VIDEO,
                     "https://www.douyin.com/note/7126745726494821640",
                     "https://www.iesdouyin.com/share/video/7126745726494821640/?region=ID",
                     "https://www.douyin.com/jingxuan?modal_id=7126745726494821640",
                     f"https://www.douyin.com/discover?a=1&modal_id=7126745726494821640"):
            self.assertEqual(urls.id_in(link), "7126745726494821640", link)

    def test_a_short_link_carries_no_id(self):
        self.assertIsNone(urls.id_in(SHORT))


class TestResolve(unittest.TestCase):
    def test_a_direct_link_needs_no_network(self):
        with mock.patch.object(urls, "_location", side_effect=AssertionError("network")):
            target = urls.resolve(VIDEO + "?previous_page=web_code_link")
        self.assertEqual(target.aweme_id, "7126745726494821640")
        self.assertEqual(target.page_url, VIDEO)

    def test_a_note_keeps_its_own_page(self):
        target = urls.resolve("https://www.douyin.com/note/7126745726494821640")
        self.assertEqual(target.page_url, "https://www.douyin.com/note/7126745726494821640")

    def test_a_share_link_is_followed_to_its_post(self):
        hop = [None, (302, "https://www.iesdouyin.com/share/video/7126745726494821640/?region=ID"),
               (302, "https://www.douyin.com/video/7126745726494821640")]
        with mock.patch.object(urls, "_location", side_effect=lambda url, timeout: hop.pop()):
            target = urls.resolve(SHORT)
        self.assertEqual((target.source, target.aweme_id), (SHORT, "7126745726494821640"))
        self.assertEqual(target.page_url, VIDEO)

    def test_the_browser_finishes_what_http_could_not(self):
        with mock.patch.object(urls, "_location", side_effect=OSError("connection reset")):
            target = urls.resolve(SHORT)
        self.assertEqual(target, urls.Target(SHORT, None, SHORT))

    def test_something_that_is_not_a_post_is_left_to_the_browser(self):
        target = urls.resolve("https://www.douyin.com/user/MS4wLjABAAAA")
        self.assertIsNone(target.aweme_id)


if __name__ == "__main__":
    unittest.main()
