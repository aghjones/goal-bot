"""
Tests for video handling.
"""

from types import SimpleNamespace
from unittest.mock import patch

import pytest
from yt_dlp.utils import DownloadError, ExtractorError

from src.output import video


@pytest.fixture(autouse=True)
def _no_sleep():
    with patch("src.output.video.time.sleep"):
        yield


@pytest.mark.parametrize("error,expected", [
    (None, True), (DownloadError("x"), False), (ExtractorError("x"), False)])
def test_download_file(error, expected):
    with patch("src.output.video.yt_dlp.YoutubeDL") as downloader:
        downloader.return_value.__enter__.return_value.download.side_effect = error
        assert video.download_file("url", "file") is expected


def test_download_retries_then_gives_up():
    with patch("src.output.video.download_file", side_effect=[False, True]):
        assert video.download("url", "file")
    with patch("src.output.video.download_file", return_value=False) as download:
        assert not video.download("url", "file")
    assert download.call_count == 5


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
