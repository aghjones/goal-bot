"""
Tests for fetching and parsing NHL data.
"""

import gzip
import json
from unittest.mock import MagicMock, patch

import pytest
import requests

from src.data.game_state import GameState
from src.parser.event import EventParser
from src.parser.game_state import GameStateParser

GOAL = {
    "homeScore": 1, "awayScore": 0, "timeInPeriod": "05:00",
    "firstName": {"default": "Leon"}, "lastName": {"default": "Draisaitl"},
    "teamAbbrev": {"default": "EDM"}}
LANDING = {"gameType": 2, "gameState": "LIVE", "summary": {"scoring": [
    {"periodDescriptor": {"number": 1, "periodType": "REG"}},
    {"periodDescriptor": {"number": 2, "periodType": "REG"}, "goals": [GOAL]}]}}
BODY = json.dumps(LANDING).encode()


@pytest.fixture(name="get")
def _get():
    with patch("src.parser.parser.requests.get") as get, patch("src.parser.parser.time.sleep"):
        yield get


def _response(body: bytes) -> MagicMock:
    return MagicMock(content=body)


@pytest.mark.parametrize("bad", [
    requests.exceptions.Timeout("x"), requests.exceptions.ConnectionError("x"),
    requests.exceptions.ChunkedEncodingError("x"), _response(b""), _response(b"\xff" * 60),
    _response(b"\x1f\x8b\x08" + b"0" * 60), _response(b"<html>" + b" " * 60)])
def test_bad_response_is_retried(get, bad):
    get.side_effect = [bad, _response(BODY)]
    assert GameStateParser(1).parse() == GameState.LIVE


def test_compressed_response(get):
    get.return_value = _response(gzip.compress(BODY))
    assert GameStateParser(1).parse() == GameState.LIVE


def test_game_state_fails_fast(get):
    get.side_effect = requests.exceptions.Timeout("x")
    assert GameStateParser(1).parse() == GameState.FUTURE
    assert get.call_count == GameStateParser.max_attempts
    assert get.call_args.kwargs["timeout"] == GameStateParser.request_timeout


def test_event_parser_finds_the_goal(get):
    get.return_value = _response(BODY)
    event = EventParser(1, 1).parse()
    assert event.scorer == "Leon Draisaitl"
    assert event.period.ordinal == "2nd"


def test_event_parser_handles_missing_goal_and_data(get):
    get.return_value = _response(BODY)
    assert EventParser(1, 9).parse() is None
    get.side_effect = requests.exceptions.Timeout("x")
    assert EventParser(1, 1).parse() is None
