import unittest

from douyin_dl import session

ID = "7126745726494821640"


def detail_for(aweme_id=ID):
    return {"aweme_id": aweme_id, "desc": "x"}


class TestVerdict(unittest.TestCase):
    def test_the_post_itself(self):
        self.assertEqual(session._verdict({"aweme_detail": detail_for()}, ID), ("detail", detail_for()))

    def test_a_detail_that_is_someone_elses_is_not_taken(self):
        self.assertEqual(session._outcome(None, {"aweme_detail": detail_for("7000000000000000001")}, ID)[0],
                         "pending")

    def test_an_image_post_is_recognised_by_its_filter_reason(self):
        answer = {"aweme_detail": None, "filter_detail": {"aweme_id": ID, "filter_reason": "images_base"}}
        self.assertEqual(session._outcome(None, answer, ID), ("images", None))

    def test_a_post_that_is_gone(self):
        for answer in ({"aweme_detail": None, "filter_detail": {"filter_reason": "core_deleled"}},
                       {"aweme_detail": None}):
            self.assertEqual(session._outcome(None, answer, ID), ("empty", None))

    def test_anything_else_is_still_pending(self):
        for answer in (None, {"status_code": 0}, '{"aweme_detail":'):
            with self.subTest(answer=answer):
                self.assertEqual(session._outcome(str(answer), None, ID), ("pending", None))

    def test_the_page_and_we_must_agree_before_calling_it_gone(self):
        gone = {"aweme_detail": None}
        self.assertEqual(session._outcome(None, gone, ID)[0], "empty")
        self.assertEqual(session._outcome('{"aweme_detail":null}', None, ID)[0], "empty")
        self.assertEqual(session._outcome('{"aweme_detail":null}', {"status_code": 1}, ID)[0], "empty")

    def test_whichever_answer_knows_more_wins(self):
        self.assertEqual(session._outcome('{"aweme_detail":null}', {"aweme_detail": detail_for()}, ID),
                         ("detail", detail_for()))
        images = '{"aweme_detail":null,"filter_detail":{"filter_reason":"images_base"}}'
        self.assertEqual(session._outcome(images, {"status_code": 1}, ID), ("images", None))


class TestRefused(unittest.TestCase):
    def test_the_reason_is_passed_on(self):
        text = session._refused(session._Answer(403, None, "Blocked by ArgusSecurityPlugin Sign Invalid"))
        self.assertIn("never finished preparing the request signature", text)
        self.assertIn("--headed", text)

    def test_an_unsigned_request(self):
        text = session._refused(session._Answer(403, None, "Blocked by ArgusSecurityPlugin Uifid Not Found"))
        self.assertIn("did not sign the request", text)

    def test_other_failures(self):
        self.assertIn("did not answer in time", session._refused(session._Answer(0, None, "timed out")))
        self.assertIn("something other than", session._refused(session._Answer(200, {"x": 1})))

    def test_the_question_sent_from_the_page(self):
        self.assertEqual(session._detail_path(ID), {"path": "/aweme/v1/web/aweme/detail/", "awemeId": ID})


class TestMessages(unittest.TestCase):
    def test_the_image_post_message_is_plain(self):
        self.assertIn("image post", session.IMAGE_POST)
        self.assertIn("downloads videos only", session.IMAGE_POST)


if __name__ == "__main__":
    unittest.main()
