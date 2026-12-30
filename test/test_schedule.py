"""
Tests for the NHL schedule.
"""

from datetime import datetime, timedelta
from unittest.mock import patch

import pytest
import requests

from src import schedule

DATE = datetime(2026, 12, 28)


@pytest.fixture(name="get")
def _get():
    with patch("src.schedule.requests.get") as get:
        yield get


def test_games_for_date(get):
    get.return_value.json.return_value = {"gameWeek": [{"games": [{"id": 1}, {"id": 2}]}]}
    assert schedule.get_games_for_date(DATE) == [1, 2]
    assert get.call_args.args[0].endswith("/2026-12-28")
    assert schedule.get_todays_games() == [1, 2]


@pytest.mark.parametrize("payload", [{}, {"gameWeek": []}])
def test_missing_games(get, payload):
    get.return_value.json.return_value = payload
    assert schedule.get_games_for_date(DATE) is None
    assert schedule.get_game_id() is None
    assert schedule.get_start_time() is None


def test_first_game_details(get):
    get.return_value.json.return_value = {"gameWeek": [{"games": [
        {"gamePk": 7, "gameDate": "2026-12-28T23:00:00Z"}]}]}
    assert schedule.get_game_id() == 7
    assert schedule.get_start_time().hour == 23


@pytest.mark.parametrize("error", [requests.exceptions.Timeout("x"),
                                   requests.exceptions.ConnectionError("x")])
def test_network_errors(get, error):
    get.side_effect = error
    assert schedule.get_games_for_date(DATE) is None
    assert schedule.get_game_id() is None
    assert schedule.get_start_time() is None


def test_dates():
    today = schedule.get_current_date()
    assert (today.hour, today.minute) == (0, 0)
    assert schedule.get_tomorrow() - today == timedelta(days=1)
    assert schedule.get_morning().hour == 7
    assert schedule.get_current_time() >= today
