"""
Tests for the text of goal posts and updates.
"""

from unittest.mock import patch

import pytest

from src.data.event import Event
from src.data.game_data import GameData
from src.data.game_type import GameType
from src.data.highlight import Highlight
from src.data.period import Period

GAME = {
    "homeTeam": {"abbrev": "NYR", "commonName": {"default": "Rangers"}},
    "awayTeam": {"abbrev": "EDM", "commonName": {"default": "Oilers"}},
    "startTimeUTC": "2026-11-01T23:00:00Z", "gameType": 2, "venue": "MSG"}


def _name(name):
    first, last = name.split(" ")
    return {"firstName": {"default": first}, "lastName": {"default": last}}


def _event(scorer="Leon Draisaitl", assists=(), period="REG", number=1, **extra):
    data = {"homeScore": 1, "awayScore": 2, "timeInPeriod": "05:00",
            "teamAbbrev": {"default": "EDM"}, "assists": [_name(x) for x in assists], **extra}
    if scorer:
        data.update(_name(scorer))
    return Event(Period(GameType(2), {"number": number, "periodType": period}), data)


def _highlight(event, game=None):
    with patch("src.data.highlight.GameDataParser") as game_parser, \
         patch("src.data.highlight.EventParser") as event_parser:
        game_parser.return_value.parse.return_value = GameData(game or GAME)
        event_parser.return_value.parse.return_value = event
        return Highlight(1, {"highlightClip": "123", "homeScore": 1, "awayScore": 2})


@pytest.mark.parametrize("event,expected", [
    (_event(), "Edmonton goal!\n\nScored by Leon Draisaitl with 15:00 left in the 1st."),
    (_event(strength="pp"), "Power play goal for Edmonton!"),
    (_event(strength="sh"), "Short-handed goal for Edmonton!"),
    (_event(strength="pp", goalModifier="empty-net"), "Empty net goal for Edmonton!"),
    (_event(period="SO", number=5, timeInPeriod="00:00"), "in the shootout."),
    (_event(assists=["Zach Hyman"]), "Assisted by Zach Hyman."),
    (_event(assists=["Zach Hyman", "Evan Bouchard"]),
     "Assisted by Zach Hyman and Evan Bouchard.")])
def test_post(event, expected):
    post = _highlight(event).get_post()
    assert expected in post
    assert "NYR: 1 | EDM: 2" in post
    assert "#EDMvsNYR #NYR #LetsGoOilers" in post


def test_no_post_until_the_details_are_known():
    assert _highlight(None).get_post() is None
    assert _highlight(None).get_footer() is None
    assert _highlight(_event(None)).get_post() is None
    unknown_team = _highlight(_event(teamAbbrev={"default": "XXX"}))
    assert unknown_team.get_post() is None
    no_game = _highlight(_event())
    no_game.game_data = None
    assert no_game.get_post() is None
    assert no_game.get_footer() is None


def test_footer_video_and_name():
    highlight = _highlight(_event())
    assert highlight.get_footer() == "\nNYR: 1 | EDM: 2\n"
    assert highlight.video.endswith("videoId=123")
    assert str(highlight) == "Highlight: 123"


@pytest.mark.parametrize("before,after,expected", [
    ([], ["Zach Hyman"], "A primary assist has been awarded to Zach Hyman."),
    ([], ["Zach Hyman", "Evan Bouchard"], "awarded to Zach Hyman and Evan Bouchard."),
    (["Zach Hyman"], ["Zach Hyman", "Evan Bouchard"],
     "A secondary assist has been awarded to Evan Bouchard."),
    (["Zach Hyman"], ["Evan Bouchard"], "The primary assist has been awarded to Evan Bouchard."),
    (["Zach Hyman", "Ty Emberson"], ["Zach Hyman", "Evan Bouchard"],
     "The secondary assist has been awarded to Evan Bouchard."),
    (["Zach Hyman", "Evan Bouchard"], ["Evan Bouchard", "Zach Hyman"],
     "Assists are now awarded to Evan Bouchard and Zach Hyman.")])
def test_assist_updates(before, after, expected):
    assert expected in _highlight(_event(assists=after)).get_reply(_event(assists=before))


def test_scorer_and_time_updates():
    reply = _highlight(_event(assists=["Zach Hyman"])).get_reply(_event("Zach Hyman"))
    assert reply.startswith("The goal is now being awarded to Leon Draisaitl. "
                            "Assisted by Zach Hyman.\n")
    assert "14:59 left in the 1st" in _highlight(
        _event(timeInPeriod="05:01")).get_reply(_event())


def test_no_update_for_missing_or_removed_details():
    assert _highlight(_event(None)).get_reply(_event()) is None
    assert _highlight(_event()).get_reply(_event(assists=["Zach Hyman"])) is None
    assert _highlight(_event()).get_reply(_event()) is None


def test_event_equality_and_identity():
    assert _event() == _event()
    assert _event() != _event("Zach Hyman")
    assert _event() != "goal"
    assert _event().is_same_goal(_event("Zach Hyman", timeInPeriod="05:02"))
    assert not _event().is_same_goal(_event(timeInPeriod="06:00"))
    assert not _event().is_same_goal(_event(homeScore=2))
    assert not _event().is_same_goal(_event(number=2))


def test_game_data():
    game = GameData(GAME)
    game.print_constants()
    assert game.get_opposition("New York") == "Edmonton"
    assert game.get_opposition("Edmonton") == "New York"
    assert game.get_opposition("Nowhere") == game.get_team_string("Nowhere") == ""
    assert game.get_team_string("New York") == "New York"
    assert game.home.full_name == "New York Rangers"
    assert GameData({**GAME, "gameType": 3}).is_playoffs
    assert "#4Nations" in GameData({**GAME, "gameType": 19}).hashtags
