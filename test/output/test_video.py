"""
Tests for video handling.
"""

import importlib
import os
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from yt_dlp.utils import DownloadError, ExtractorError

from src.output import video


@pytest.fixture(name="sleep", autouse=True)
def _sleep():
    with patch("src.output.video.time.sleep") as sleep:
        yield sleep


@pytest.mark.parametrize("errors,formats,expected", [
    ([None], 1, True),
    ([DownloadError("no 1080p"), None], 2, True),
    ([DownloadError("no 1080p"), DownloadError("not ready")], 2, False),
    ([ExtractorError("not ready"), ExtractorError("not ready")], 2, False)])
def test_download_tries_each_format_once(sleep, errors, formats, expected):
    with patch("src.output.video.yt_dlp.YoutubeDL") as downloader:
        download = downloader.return_value.__enter__.return_value.download
        download.side_effect = errors
        with patch.object(video.log, "info") as info:
            assert video.download("url", "file") is expected
    assert ([call.args[0]["format"] for call in downloader.call_args_list]
            == list(video.VIDEO_FORMATS[:formats]))
    sleep.assert_not_called()
    if not expected:
        info.assert_called_once()
        assert info.call_args.args[0].startswith("Video is not ready yet: url - not ready")
    elif formats > 1:
        info.assert_called_once_with("Video is not available in 1080p: url - no 1080p")


def test_download_can_join_separate_video_and_audio():
    with patch("src.output.video.yt_dlp.YoutubeDL") as downloader:
        video.download("url", "file.mp4")
    options = downloader.call_args.args[0]
    assert os.path.isfile(options["ffmpeg_location"])
    assert options["format"] == "bestvideo[height=1080]+bestaudio"
    assert options["merge_output_format"] == "mp4"
    # A video with missing parts must not count as a success
    assert options["skip_unavailable_fragments"] is False


def test_system_ffmpeg_is_given_as_a_full_path():
    try:
        with patch("imageio_ffmpeg.get_ffmpeg_exe", return_value="ffmpeg"), \
             patch("shutil.which", return_value="/usr/bin/ffmpeg"):
            importlib.reload(video)
            assert video.FFMPEG_PATH == "/usr/bin/ffmpeg"
    finally:
        importlib.reload(video)


def test_duration_comes_from_the_video_track():
    tracks = [SimpleNamespace(track_type="Audio", duration=1),
              SimpleNamespace(track_type="Video", duration=None),
              SimpleNamespace(track_type="Video", duration=2500)]
    with patch("src.output.video.pymediainfo.MediaInfo.parse") as parse:
        parse.return_value.tracks = tracks
        assert video.get_duration("file") == 2.5
        parse.return_value.tracks = []
        assert video.get_duration("file") == 0


def test_long_video_keeps_its_last_part(tmp_path):
    source = tmp_path / "clip.mp4"
    source.write_bytes(b"long")

    def trim(_source, start, end, target):
        assert (start, end) == (20, 120)
        with open(target, "wb") as file:
            file.write(b"short")

    with patch("src.output.video.get_duration", return_value=120), \
         patch("src.output.video.ffmpeg_extract_subclip", side_effect=trim):
        video.normalize_video(str(source))
    assert video.read(str(source)) == b"short"


def test_read_and_remove(tmp_path):
    source = tmp_path / "clip.mp4"
    source.write_bytes(b"data")
    assert video.read(str(source)) == b"data"
    video.remove(str(source))
    assert video.read(str(source)) is None
    video.remove(str(source))


@pytest.mark.parametrize("error,attempts", [
    (PermissionError("locked"), video.DELETE_RETRY_ATTEMPTS), (OSError("bad"), 1)])
def test_remove_never_raises(error, attempts):
    with patch("src.output.video.os.remove", side_effect=error) as remove:
        video.remove("file")
    assert remove.call_count == attempts
