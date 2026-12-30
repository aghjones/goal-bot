"""
Unit tests for the PostReply command.
"""

from unittest.mock import MagicMock, patch

from src.command.post_reply import PostReply

PARENTS = {"bluesky": {"uri": "u", "cid": "c"}, "twitter": {"id": "1"}}


def _command(text, post_id=None, event="old event") -> PostReply:
    updated, previous = MagicMock(), MagicMock()
    updated.get_reply.return_value = text
    previous.post_id = post_id
    previous.event = event
    return PostReply(updated, previous)


@patch("src.command.post_reply.output.reply")
def test_reply_is_sent_to_the_original_posts(reply_mock):
    _command("Update", PARENTS).execute()
    reply_mock.assert_called_once_with(PARENTS, "Update")


@patch("src.command.post_reply.output.reply")
def test_nothing_is_sent_without_text_parent_or_event(reply_mock):
    _command(None, PARENTS).execute()
    _command("Update", None).execute()
    _command("Update", PARENTS, event=None).execute()
    reply_mock.assert_not_called()
