"""
Tests for posting to Bluesky.
"""

from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest
import requests

from src.command.post_highlight import PostHighlight
from src.output import output as output_module
from src.output.bluesky import BlueSky

GOAL = "Ottawa goal!\n\nScored by A B with 14:42 left in the 1st.\n\nCHI: 0 | OTT: 1\n\n#OTTvsCHI"
NEXT_GOAL = GOAL.replace("CHI: 0", "CHI: 1")
SESSION = {"did": "did:plc:x", "accessJwt": "a", "refreshJwt": "r"}
PARENT = {"uri": "parent-uri", "cid": "parent-cid"}


def _response(payload=None, ok=True, error=None):
    response = MagicMock(ok=ok, status_code=200 if ok else 500, text="body")
    response.json.return_value = payload
    if error is not None:
        response.json.side_effect = error
    return response


def _feed(*texts, cursor=None, created="2026-12-20T17:00:00Z"):
    feed = {"feed": [{"post": {"uri": "found-uri", "cid": "found-cid",
                               "record": {"text": text, "createdAt": created}}}
                     for text in texts]}
    return {**feed, "cursor": cursor} if cursor else feed


class _Api:
    """
    Stands in for the Bluesky HTTP API.
    """

    def __init__(self):
        self.records = []
        self.create = _response({"uri": "new-uri", "cid": "new-cid"})
        self.session = _response(SESSION)
        self.upload = _response({"blob": {"ref": "blob"}})
        self.feeds = [_response(_feed())]
        self.feed_params = []

    def post(self, url, **kwargs):
        if url.endswith("createSession"):
            result = self.session
        elif url.endswith("uploadBlob"):
            result = self.upload
        else:
            self.records.append(kwargs["json"]["record"])
            result = self.create
        if isinstance(result, Exception):
            raise result
        return result

    def get(self, _url, **kwargs):
        self.feed_params.append(kwargs["params"])
        result = self.feeds.pop(0) if len(self.feeds) > 1 else self.feeds[0]
        if callable(result) and not isinstance(result, MagicMock):
            result = result()
        if isinstance(result, Exception):
            raise result
        return result


@pytest.fixture(name="api")
def _api():
    api = _Api()
    with patch("src.output.bluesky.requests.post", api.post), \
         patch("src.output.bluesky.requests.get", api.get), \
         patch("src.output.bluesky.time.sleep"), \
         patch("src.output.bluesky.video") as video:
        video.download.return_value = True
        video.read.return_value = b"data"
        yield api


@pytest.fixture(name="bluesky")
def _bluesky(api):  # pylint: disable=unused-argument
    with patch("src.output.bluesky.schedule.get_current_date",
               return_value=datetime(2026, 12, 20)), \
         patch("src.output.bluesky.atproto.Client"):
        return BlueSky()


def test_first_goal_after_restart_is_not_posted_again(api, bluesky):
    api.feeds = [_response(_feed(GOAL))]
    highlight = MagicMock(post_id={}, partial_attempts=0, video="https://video")
    highlight.get_post.return_value = GOAL
    with patch.object(output_module.output, "_outputters", [bluesky]):
        PostHighlight(highlight).execute()
    assert api.records == []
    assert "_duplicate" in highlight.post_id


def test_history_is_read_past_the_first_page(api, bluesky):
    api.feeds = [_response(_feed(NEXT_GOAL, cursor="page2")), _response(_feed(GOAL))]
    assert bluesky.has_posted_today(GOAL)
    assert [params.get("cursor") for params in api.feed_params] == [None, "page2"]


def test_history_stops_at_the_first_page_from_another_day(api, bluesky):
    api.feeds = [_response(_feed("old", cursor="more", created="2026-12-01T17:00:00Z"))]
    assert not bluesky.has_posted_today(GOAL)
    assert len(api.feed_params) == 1


def test_history_is_retried_when_it_could_not_be_loaded(api, bluesky):
    api.feeds = [requests.exceptions.ConnectionError("down"), _response(_feed(GOAL))]
    assert not bluesky.has_posted_today(GOAL)
    assert bluesky.has_posted_today(GOAL)


def test_nothing_is_sent_until_the_history_is_loaded(api, bluesky):
    api.feeds = [requests.exceptions.ConnectionError("down")]
    assert not bluesky.is_ready()
    assert bluesky.post(GOAL) is None
    assert bluesky.reply(PARENT, GOAL) is None
    assert bluesky.post_with_media(GOAL, "v") is None
    assert bluesky.reply_with_media(PARENT, GOAL, "v") is None
    api.feeds = [_response(_feed(GOAL))]
    assert bluesky.is_ready()
    assert bluesky.post_with_media(GOAL, "v") is None
    assert bluesky.reply_with_media(PARENT, GOAL, "v") is None
    assert api.records == []


def test_post_that_appears_late_after_a_timeout_is_not_repeated(api, bluesky):
    assert bluesky.is_ready()
    api.create = requests.exceptions.Timeout("slow")
    assert bluesky.post(GOAL) is None
    api.feeds = [_response(_feed(GOAL))]
    assert bluesky.post(GOAL) is None
    assert len(api.records) == 1


def test_post_with_media(api, bluesky):
    assert bluesky.post_with_media(GOAL, "https://video") == {"uri": "new-uri", "cid": "new-cid"}
    assert api.records[0]["embed"]["video"] == {"ref": "blob"}
    assert api.records[0]["facets"][0]["features"][0]["tag"] == "OTTvsCHI"
    assert bluesky.has_posted(GOAL)


def test_reply_references_the_parent(api, bluesky):
    assert bluesky.reply(PARENT, "Update") is not None
    assert bluesky.reply_with_media(PARENT, "Update with video", "https://video") is not None
    for record in api.records:
        assert record["reply"] == {"root": PARENT, "parent": PARENT}


def test_reply_needs_a_complete_parent(api, bluesky):
    for parent in (None, {}, {"uri": "u"}):
        assert bluesky.reply(parent, "Update") is None
        assert bluesky.reply_with_media(parent, "Update", "https://video") is None
    assert api.records == []


def test_text_posts_skip_duplicates_and_long_text(api, bluesky):
    assert bluesky.post("Hello") is not None
    assert bluesky.post("Hello") is None
    assert bluesky.reply(PARENT, "Hello") is None
    for send in (bluesky.post, lambda text: bluesky.reply(PARENT, text),
                 lambda text: bluesky.post_with_media(text, "v"),
                 lambda text: bluesky.reply_with_media(PARENT, text, "v")):
        assert send("x" * 241) is None
    assert len(api.records) == 1


@pytest.mark.parametrize("session", [
    requests.exceptions.ConnectionError("down"), _response(ok=False),
    _response(error=ValueError("not json")), _response({"did": "x"})])
def test_nothing_is_sent_without_a_session(api, bluesky, session):
    api.session = session
    assert bluesky.post("Hello") is None
    assert bluesky.reply(PARENT, "Hello") is None
    assert bluesky.post_with_media(GOAL, "v") is None
    assert bluesky.reply_with_media(PARENT, GOAL, "v") is None
    assert api.records == []


@pytest.mark.parametrize("upload", [
    requests.exceptions.ConnectionError("down"), _response(ok=False)])
def test_failed_upload_is_not_posted(api, bluesky, upload):
    api.upload = upload
    assert bluesky.post_with_media(GOAL, "v") is None
    assert bluesky.reply_with_media(PARENT, GOAL, "v") is None
    assert api.records == []


@pytest.mark.parametrize("create", [_response(ok=False), _response({"unexpected": 1})])
def test_rejected_post_returns_none(api, bluesky, create):
    api.create = create
    assert bluesky.post("Hello") is None


def test_post_created_despite_a_timeout_is_found(api, bluesky):
    api.create = requests.exceptions.Timeout("slow")
    api.feeds = [_response(_feed()), lambda: _response(
        _feed("Hello", created=api.records[0]["createdAt"]))]
    assert bluesky.post("Hello") == {"uri": "found-uri", "cid": "found-cid"}
    assert bluesky.has_posted("Hello")


def test_post_lost_to_a_timeout_can_be_retried(api, bluesky):
    api.create = requests.exceptions.Timeout("slow")
    api.feeds = [_response(_feed("Hello", created="2026-01-01T00:00:00Z"))]
    assert bluesky.post("Hello") is None
    assert not bluesky.has_posted("Hello")


def test_changing_the_reference_date_reloads_history(api, bluesky):
    bluesky.has_posted_today("x")
    api.feeds = [_response(_feed(GOAL))]
    bluesky.set_duplicate_reference_date(datetime(2026, 12, 19))
    assert bluesky.has_posted(GOAL)
