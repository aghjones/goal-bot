"""
Tests for video handling.
"""

from types import SimpleNamespace
from unittest.mock import patch

import pytest
from yt_dlp.utils import DownloadError, ExtractorError

from src.output import video


@pytest.fixture(name="sleep", autouse=True)
def _sleep():
    with patch("src.output.video.time.sleep") as sleep:
        yield sleep


@pytest.mark.parametrize("error,expected", [
    (None, True), (DownloadError("not ready"), False), (ExtractorError("not ready"), False)])
def test_download_tries_once_and_logs_the_reason(sleep, error, expected):
    with patch("src.output.video.yt_dlp.YoutubeDL") as downloader:
        download = downloader.return_value.__enter__.return_value.download
        download.side_effect = error
        with patch.object(video.log, "info") as info:
            assert video.download("url", "file") is expected
    download.assert_called_once()
    sleep.assert_not_called()
    assert expected or "not ready" in info.call_args.args[0]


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
