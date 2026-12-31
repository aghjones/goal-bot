"""
Tests for sending posts and replies to every output.
"""

from unittest.mock import MagicMock, patch

import pytest

from src.output import output as module


@pytest.fixture(name="outputs")
def _outputs():
    outputs = {}
    for name in ("bluesky", "twitter"):
        outputs[name] = MagicMock()
        outputs[name].name.return_value = name
        outputs[name].has_posted.return_value = False
        outputs[name].reply.return_value = {"id": name + "-reply"}
    with patch.object(module.output, "_outputters", list(outputs.values())):
        yield outputs


def test_reply_is_only_sent_where_the_goal_was_posted(outputs):
    result = module.reply({"bluesky": {"uri": "u"}, "twitter": None}, "Update")
    assert result == {"bluesky": {"id": "bluesky-reply"}}
    outputs["bluesky"].reply.assert_called_once_with({"uri": "u"}, "Update")
    outputs["twitter"].reply.assert_not_called()


def test_post_and_clear_reach_every_output(outputs):
    assert set(module.post("Hello")) == {"bluesky", "twitter"}
    module.clear_posts()
    for output in outputs.values():
        output.post.assert_called_once_with("Hello")
        output.clear_posts.assert_called_once_with()


def test_media_is_downloaded_once_and_removed(outputs):
    with patch.object(module, "video") as video, \
         patch.object(module.os.path, "exists",
                      side_effect=lambda path: not path.startswith("http")):
        video.download.return_value = True
        module.post_with_media("Goal", "https://v/index.html?videoId=6409949650112")
        module.reply_with_media({"bluesky": {"uri": "u"}}, "Goal",
                                "https://v/index.html?videoId=6409949650112")
    assert video.download.call_count == 2
    assert video.remove.call_count == 2
    filename = outputs["bluesky"].post_with_media.call_args.args[1]
    assert outputs["twitter"].post_with_media.call_args.args[1] == filename
    outputs["twitter"].reply_with_media.assert_not_called()


def test_failed_download_is_not_posted(outputs):
    with patch.object(module, "video") as video:
        video.download.return_value = False
        with pytest.raises(module.MediaNotReady):
            module.post_with_media("Goal", "https://v/1")
        assert module.reply_with_media({"bluesky": {"uri": "u"}}, "Goal",
                                       "https://v/1") == {"bluesky": None}
    outputs["bluesky"].post_with_media.assert_not_called()


def test_outputs_without_history_are_not_ready(outputs):
    assert module.not_ready() == []
    outputs["twitter"].is_ready.return_value = False
    assert module.not_ready() == ["twitter"]


def test_dry_run_only_prints():
    with patch.object(module, "BlueSky"), patch.object(module, "Tweeter"):
        output = module.Output()
        assert not output.dry_run
        output.dry_run = True
        assert output.dry_run
        assert [outputter.name() for outputter in output.outputters] == ["printer"]
