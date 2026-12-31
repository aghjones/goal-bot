"""
Tests for posting to Twitter.
"""

from types import SimpleNamespace
from unittest.mock import patch

import pytest
import requests
import tweepy

from src.output.tweeter import TWITTER_HISTORY_RETRY_SECONDS, TWITTER_POST_ATTEMPTS, Tweeter

GOAL = "Ottawa goal!\n\nCHI: 0 | OTT: 1\n\n#OTTvsCHI"
PARENT = {"id": "9"}


@pytest.fixture(name="client")
def _client():
    with patch("src.output.tweeter.tweepy.Client") as client, \
         patch("src.output.tweeter.tweepy.API") as api, \
         patch("src.output.tweeter.time.sleep"), \
         patch("src.output.tweeter.video") as video:
        video.download.return_value = True
        client = client.return_value
        client.get_user.return_value = SimpleNamespace(data={"id": 5})
        client.get_users_tweets.return_value = None
        client.create_tweet.return_value = SimpleNamespace(data={"id": "1"})
        client.api = api.return_value
        client.api.media_upload.return_value.media_id_string = "77"
        client.video = video
        yield client


@pytest.mark.parametrize("error", [
    requests.exceptions.ConnectionError("down"), requests.exceptions.ReadTimeout("slow"),
    tweepy.TweepyException("denied")])
def test_startup_survives_twitter_being_unavailable(client, error):
    client.get_user.side_effect = error
    client.get_users_tweets.side_effect = error
    tweeter = Tweeter()
    assert tweeter.name() == "twitter"
    assert not tweeter.is_ready()
    assert tweeter.post(GOAL) is None
    assert tweeter.reply(PARENT, GOAL) is None
    assert tweeter.post_with_media(GOAL, "v") is None
    assert tweeter.reply_with_media(PARENT, GOAL, "v") is None
    client.create_tweet.assert_not_called()


def test_history_is_loaded_when_needed_and_retried_after_a_while(client):
    tweeter = Tweeter()
    client.get_users_tweets.assert_not_called()
    page = SimpleNamespace(data=[SimpleNamespace(text="one")], meta={"next_token": "n"})
    last = SimpleNamespace(data=[SimpleNamespace(text=GOAL)], meta={})
    client.get_users_tweets.side_effect = [page, tweepy.TweepyException("429"), page, last]
    with patch("src.output.tweeter.time.monotonic", return_value=1000.0) as clock:
        # Part of the history is not enough
        assert not tweeter.is_ready() and not tweeter.is_ready()
        assert client.get_users_tweets.call_count == 2
        clock.return_value += TWITTER_HISTORY_RETRY_SECONDS
        assert tweeter.is_ready()
    assert tweeter.has_posted_today(GOAL)
    assert client.get_users_tweets.call_count == 4


@pytest.mark.parametrize("text", [GOAL, "Update: A & B"])
def test_tweet_created_despite_a_timeout_is_found(client, text):
    tweeter = Tweeter()
    assert tweeter.is_ready()
    client.create_tweet.side_effect = requests.exceptions.Timeout("slow")
    client.get_users_tweets.return_value = SimpleNamespace(
        data=[SimpleNamespace(text=text.replace("&", "&amp;"), id=8)], meta={})
    assert tweeter.post(text) == {"id": "8"}
    client.create_tweet.assert_called_once()
    assert tweeter.has_posted(text)


def test_tweet_is_not_repeated_when_we_cannot_tell_if_it_was_created(client):
    tweeter = Tweeter()
    assert tweeter.is_ready()
    client.create_tweet.side_effect = requests.exceptions.Timeout("slow")
    client.get_users_tweets.side_effect = tweepy.TweepyException("429")
    assert tweeter.post(GOAL) is None
    assert tweeter.post(GOAL) is None
    client.create_tweet.assert_called_once()


def test_history_is_loaded_from_every_page(client):
    client.get_users_tweets.side_effect = [
        SimpleNamespace(data=[SimpleNamespace(text="one")], meta={"next_token": "n"}),
        SimpleNamespace(data=[SimpleNamespace(text="two")], meta={})]
    tweeter = Tweeter()
    assert tweeter.is_ready()
    assert tweeter.posts == ["one", "two"]


def test_post_and_reply(client):
    tweeter = Tweeter()
    assert tweeter.post("Hello") == {"id": "1"}
    assert tweeter.reply(PARENT, "Update") == {"id": "1"}
    assert client.create_tweet.call_args.kwargs["in_reply_to_tweet_id"] == "9"
    assert tweeter.has_posted("Hello") and tweeter.has_posted("Update")


def test_post_and_reply_with_media(client):
    tweeter = Tweeter()
    assert tweeter.post_with_media(GOAL, "https://video") == {"id": "1"}
    assert tweeter.reply_with_media(PARENT, "Update", "https://video") == {"id": "1"}
    assert client.create_tweet.call_args.kwargs["media_ids"] == ["77"]


def test_duplicates_long_text_and_missing_parents_are_not_sent(client):
    tweeter = Tweeter()
    tweeter.add_post(GOAL)
    for text in (GOAL, "x" * 241):
        assert tweeter.post(text) is None
        assert tweeter.reply(PARENT, text) is None
        assert tweeter.post_with_media(text, "v") is None
        assert tweeter.reply_with_media(PARENT, text, "v") is None
    for parent in (None, {}):
        assert tweeter.reply(parent, "Update") is None
        assert tweeter.reply_with_media(parent, "Update", "v") is None
    client.create_tweet.assert_not_called()


def test_network_errors_are_retried(client):
    client.create_tweet.side_effect = [requests.exceptions.Timeout("slow"),
                                       SimpleNamespace(data={"id": "2"})]
    assert Tweeter().post("Hello") == {"id": "2"}
    client.create_tweet.side_effect = requests.exceptions.Timeout("slow")
    client.create_tweet.reset_mock()
    assert Tweeter().post("Again") is None
    assert client.create_tweet.call_count == TWITTER_POST_ATTEMPTS


def test_rejected_tweet_is_not_recorded(client):
    client.create_tweet.side_effect = tweepy.TweepyException("429")
    tweeter = Tweeter()
    assert tweeter.post("Hello") is None
    assert not tweeter.has_posted("Hello")


def test_failed_media_is_not_tweeted(client):
    tweeter = Tweeter()
    client.api.media_upload.side_effect = tweepy.TweepyException("bad video")
    assert tweeter.post_with_media(GOAL, "https://video") is None
    assert tweeter.reply_with_media(PARENT, GOAL, "https://video") is None
    client.video.download.return_value = False
    assert tweeter.post_with_media(GOAL, "https://video") is None
    assert tweeter.reply_with_media(PARENT, GOAL, "https://video") is None
    client.create_tweet.assert_not_called()
