"""
Unit tests for GameThread.
"""

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest
import requests

from src.data.game_state import GameState
from src.game_thread import GameThread


@pytest.fixture(name="thread")
def _thread():
    with patch("src.game_thread.GameDataParser") as parser, patch("src.game_thread.pause"):
        parser.return_value.parse.return_value.date = datetime.now(timezone.utc)
        thread = GameThread(1)
        thread.parser = MagicMock()
        yield thread


def _run_without_postgame(thread) -> None:
    with patch("src.game_thread.POSTGAME_MAXIMUM", timedelta(0)):
        thread.run()


def test_parse_error_does_not_end_game_coverage(thread):
    thread.parser.parse.side_effect = [
        requests.exceptions.ChunkedEncodingError("dropped"), KeyError("summary"), None]
    with patch.object(thread, "is_game_over", side_effect=[False, False, False, True]):
        _run_without_postgame(thread)
    assert thread.parser.parse.call_count == 3


def test_game_state_error_does_not_end_game_coverage(thread):
    with patch.object(thread, "is_game_over", side_effect=[AttributeError("list"), False, True]):
        _run_without_postgame(thread)
    assert thread.parser.parse.call_count >= 1


def _postgame_minutes(thread, unposted) -> float:
    """
    Run the post-game loop on a fake clock and return how many minutes it lasted.
    unposted is called with the number of minutes since the end of the game.
    """
    start = datetime(2026, 10, 31, 21, 0, tzinfo=timezone.utc)
    clock = [start]

    def elapsed() -> float:
        return (clock[0] - start).total_seconds() / 60

    def advance(seconds) -> None:
        clock[0] += timedelta(seconds=seconds)

    thread.parser.has_unposted_goals.side_effect = lambda: unposted(elapsed())
    with patch("src.game_thread.datetime") as fake, patch("src.game_thread.pause") as pause, \
         patch.object(thread, "is_game_over", return_value=True):
        fake.now.side_effect = lambda *_: clock[0]
        pause.seconds.side_effect = advance
        thread.run()
    return elapsed()


@pytest.mark.parametrize("unposted,minutes", [
    (lambda _: False, 0),           # Everything is already posted
    (lambda now: now < 10, 10),
    (lambda now: now < 46, 46),     # TBL@NSH on Oct 31, 2026: the clip took 46 minutes
    (lambda _: True, 120),          # The clip never arrives
])
def test_postgame_waits_for_unposted_goals(thread, unposted, minutes):
    assert _postgame_minutes(thread, unposted) == pytest.approx(minutes, abs=0.2)


def test_missing_game_data_is_not_tracked(thread):
    thread.game_data = None
    thread.run()
    thread.parser.parse.assert_not_called()
    assert thread.has_started()


def test_has_started_follows_the_scheduled_time(thread):
    thread.game_data.date = datetime.now(timezone.utc) + timedelta(hours=1)
    assert not thread.has_started()
    thread.game_data.date = datetime.now(timezone.utc) - timedelta(hours=1)
    assert thread.has_started()


@pytest.mark.parametrize("state,over", [(GameState.LIVE, False), (GameState.HARD_FINAL, False),
                                        (GameState.OFFICIAL, True)])
def test_only_official_games_are_over(thread, state, over):
    with patch("src.game_thread.GameStateParser") as parser:
        parser.return_value.parse.return_value = state
        assert thread.is_game_over() is over
