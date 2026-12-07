import unittest

from douyin_dl import naming


class TestTitle(unittest.TestCase):
    def test_the_caption_before_the_hashtags(self):
        self.assertEqual(naming.title_of("害怕你的眼泪 #结婚 #愿每个女孩都能嫁给爱情"),
                         "害怕你的眼泪")

    def test_a_caption_made_only_of_hashtags_keeps_their_words(self):
        self.assertEqual(naming.title_of("#短发 #发型教程"), "短发 发型教程")

    def test_characters_a_filesystem_refuses_are_replaced(self):
        self.assertEqual(naming.title_of('a/b\\c:d*e?f"g<h>i|j'), "a b c d e f g h i j")

    def test_nothing_is_left_empty(self):
        self.assertEqual(naming.title_of(None), "douyin")
        self.assertEqual(naming.title_of("  "), "douyin")
        self.assertEqual(naming.title_of("#a#"), "a")

    def test_long_titles_are_cut_without_breaking_a_character(self):
        title = naming.title_of("泪" * 400)
        self.assertLessEqual(len(title.encode()), naming._TITLE_BYTES)
        self.assertTrue(title.startswith("泪泪泪"))

    def test_whitespace_is_tidied(self):
        self.assertEqual(naming.title_of("a  b\n\tc "), "a b c")


class TestFileStem(unittest.TestCase):
    def test_date_title_and_id(self):
        detail = {"aweme_id": "7126745726494821640", "create_time": 1620905839}
        self.assertEqual(naming.file_stem(detail, "小小水手"), "20210513_小小水手_7126745726494821640")

    def test_a_missing_date_does_not_fail(self):
        self.assertEqual(naming.file_stem({"aweme_id": "1"}, "x"), "00000000_x_1")


if __name__ == "__main__":
    unittest.main()
