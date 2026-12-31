"""
Unit tests for PostHighlight retry state handling.
"""

import unittest
from unittest.mock import patch
from typing import Dict, Optional

from src.command.post_highlight import MAX_PARTIAL_ATTEMPTS, PostHighlight
from src.output.output import MediaNotReady


class _FakeHighlight:
    def __init__(self) -> None:
        self.video = "https://example.test/video"
        self.post_id: Dict[str, Optional[Dict[str, str]]] = {}
        self.is_pending = False
        self.partial_attempts = 0
        self.retry_at = 0.0
        self.waiting_for_clip_since = None

    def get_post(self):
        return "Goal text\n\nColorado: 3 Minnesota: 2"

    def get_footer(self):
        return "Colorado: 3 Minnesota: 2"


class TestPostHighlight(unittest.TestCase):
    def setUp(self) -> None:
        patcher = patch("src.command.post_highlight.output.not_ready", return_value=[])
        self.not_ready = patcher.start()
        self.addCleanup(patcher.stop)

    @patch("src.command.post_highlight.tracker")
    @patch("src.command.post_highlight.output.post_with_media")
    @patch("src.command.post_highlight.output.has_posted_today")
    def test_output_that_is_not_ready_is_skipped_until_it_is(self, has_posted_today_mock, post_with_media_mock, tracker_mock):
        has_posted_today_mock.return_value = {"bluesky": False, "twitter": False}
        post_with_media_mock.return_value = {"bluesky": {"uri": "u"}, "twitter": None}
        self.not_ready.return_value = ["twitter"]

        # It never gives up, however long this takes
        highlight = _FakeHighlight()
        for _ in range(MAX_PARTIAL_ATTEMPTS * 2):
            PostHighlight(highlight).execute()
            self.assertTrue(post_with_media_mock.call_args.args[2]["twitter"])
            self.assertEqual(highlight.post_id, {"bluesky": {"uri": "u"}, "_retry": None})
            self.assertGreater(highlight.retry_at, 0)
        tracker_mock.record_post.assert_called_with("twitter", False)

        self.not_ready.return_value = []
        post_with_media_mock.return_value = {"bluesky": None, "twitter": {"id": "1"}}
        PostHighlight(highlight).execute()
        self.assertEqual(post_with_media_mock.call_args.args[2], {"bluesky": True, "twitter": False})
        self.assertEqual(highlight.post_id, {"bluesky": {"uri": "u"}, "twitter": {"id": "1"}})

    @patch("src.command.post_highlight.output.post_with_media")
    @patch("src.command.post_highlight.output.has_posted_today")
    def test_transient_failure_resets_post_id_for_retry(self, has_posted_today_mock, post_with_media_mock):
        has_posted_today_mock.return_value = {"bluesky": False, "twitter": False}
        post_with_media_mock.return_value = {"bluesky": None, "twitter": None}

        highlight = _FakeHighlight()
        command = PostHighlight(highlight)
        command.execute()

        self.assertEqual(highlight.post_id, {})

    @patch("src.command.post_highlight.output.post_with_media")
    @patch("src.command.post_highlight.output.has_posted_today")
    def test_all_duplicate_keeps_terminal_state(self, has_posted_today_mock, post_with_media_mock):
        has_posted_today_mock.return_value = {"bluesky": True, "twitter": True}
        post_with_media_mock.return_value = {"bluesky": None, "twitter": None}

        highlight = _FakeHighlight()
        command = PostHighlight(highlight)
        command.execute()

        self.assertEqual(
            highlight.post_id,
            {"bluesky": None, "twitter": None, "_duplicate": None},
        )

    @patch("src.command.post_highlight.output.post_with_media")
    @patch("src.command.post_highlight.output.has_posted_today")
    def test_partial_duplicate_failure_stops_after_limited_retries(self, has_posted_today_mock, post_with_media_mock):
        has_posted_today_mock.return_value = {"bluesky": False, "twitter": True}
        post_with_media_mock.return_value = {"bluesky": None, "twitter": None}

        highlight = _FakeHighlight()
        for _ in range(MAX_PARTIAL_ATTEMPTS - 1):
            PostHighlight(highlight).execute()
            self.assertIn("_retry", highlight.post_id)
        PostHighlight(highlight).execute()

        self.assertEqual(
            highlight.post_id,
            {"bluesky": None, "twitter": None, "_duplicate": None},
        )

    @patch("src.command.post_highlight.output.post_with_media")
    @patch("src.command.post_highlight.output.has_posted_today")
    def test_partial_failure_retries_only_the_failed_output(self, has_posted_today_mock, post_with_media_mock):
        has_posted_today_mock.return_value = {"bluesky": False, "twitter": False}
        post_with_media_mock.return_value = {"bluesky": None, "twitter": {"id": "1"}}

        highlight = _FakeHighlight()
        PostHighlight(highlight).execute()

        self.assertIn("_retry", highlight.post_id)
        self.assertEqual(highlight.post_id["twitter"], {"id": "1"})
        self.assertGreater(highlight.retry_at, 0)

        post_with_media_mock.return_value = {"bluesky": {"uri": "u"}, "twitter": None}
        PostHighlight(highlight).execute()

        self.assertEqual(post_with_media_mock.call_args.args[2], {"bluesky": False, "twitter": True})
        self.assertEqual(highlight.post_id, {"bluesky": {"uri": "u"}, "twitter": {"id": "1"}})

    @patch("src.command.post_highlight.output.post_with_media")
    @patch("src.command.post_highlight.output.has_posted_today")
    def test_duplicate_status_is_passed_to_post_with_media(self, has_posted_today_mock, post_with_media_mock):
        duplicate_status = {"bluesky": False, "twitter": True}
        has_posted_today_mock.return_value = duplicate_status
        post_with_media_mock.return_value = {"bluesky": None, "twitter": None}

        highlight = _FakeHighlight()
        command = PostHighlight(highlight)
        command.execute()

        post_with_media_mock.assert_called_once_with(
            highlight.get_post(),
            highlight.video,
            duplicate_status,
        )
        self.assertFalse(highlight.is_pending)

    @patch("src.command.post_highlight.output.post_with_media")
    @patch("src.command.post_highlight.output.has_posted_today")
    def test_clip_that_is_not_ready_is_retried_later(self, has_posted_today_mock, post_with_media_mock):
        has_posted_today_mock.return_value = {"bluesky": False, "twitter": False}
        post_with_media_mock.side_effect = MediaNotReady

        highlight = _FakeHighlight()
        PostHighlight(highlight).execute()
        self.assertEqual(highlight.post_id, {"_retry": None})
        self.assertGreater(highlight.retry_at, 0)
        self.assertFalse(highlight.is_pending)

        # The wait is measured from the first attempt
        since = highlight.waiting_for_clip_since
        self.assertIsNotNone(since)
        PostHighlight(highlight).execute()
        self.assertIs(highlight.waiting_for_clip_since, since)

        post_with_media_mock.side_effect = None
        post_with_media_mock.return_value = {"bluesky": {"uri": "u"}, "twitter": {"id": "1"}}
        PostHighlight(highlight).execute()
        self.assertEqual(highlight.post_id, post_with_media_mock.return_value)
        self.assertIsNone(highlight.waiting_for_clip_since)


if __name__ == "__main__":
    unittest.main()
