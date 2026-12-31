"""
Tests for the status page.
"""

import logging
from datetime import timedelta
from unittest.mock import MagicMock, patch

import pytest
from flask import Flask

from src import bot, status
from src.command.command_queue import CommandQueue, State
from src.output import output as output_module
from src.tracker import Tracker, now, MAX_ERRORS


@pytest.fixture(name="tracker", autouse=True)
def _tracker():
    fresh = Tracker()
    with patch.object(status, "tracker", fresh), patch.object(output_module, "tracker", fresh), \
         patch.object(bot, "tracker", fresh):
        yield fresh


@pytest.fixture(name="queue", autouse=True)
def _queue():
    queue = CommandQueue()
    with patch.object(status, "command_queue", queue):
        yield queue


def _game(alive=True, complete=False, started=True, data_age=timedelta(0)) -> MagicMock:
    game = MagicMock(game_id=1, ident=5, is_complete=complete, start_time=now() - data_age)
    game.is_alive.return_value = alive
    game.has_started.return_value = started
    game.game_data.date = now() - timedelta(hours=1)
    game.last_data_at = now() - data_age
    game.parser.waiting_for_clip_since.return_value = None
    return game


def _check(name: str, games=()) -> dict:
    with patch.object(bot.threads, "get", return_value=list(games)):
        return next(check for check in status.get_status()["checks"] if check["name"] == name)


def test_status_page_is_json(monkeypatch):
    monkeypatch.setenv("DASHBOARD_TOKEN", "secret")
    app = Flask(__name__)
    status.register_status_route(app)
    assert app.test_client().get("/status").status_code == 403
    response = app.test_client().get("/status", headers={"Authorization": "Bearer secret"})
    assert response.status_code == 200
    assert {"version", "started_at", "checks", "facts", "errors"} == set(response.json)


def test_public_page_only_says_whether_there_is_a_problem(tracker):
    app = Flask(__name__)
    status.register_status_route(app)
    client = app.test_client()
    tracker.record_schedule([1])
    tracker.record_post("twitter", False)
    response = client.get("/up")
    assert (response.status_code, response.text) == (200, "OK")
    tracker.record_schedule(None)
    response = client.get("/up")
    assert (response.status_code, response.text) == (503, "Problem")


def test_version_comes_from_the_deploy(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert status.get_status()["version"] == "dev"
    (tmp_path / "VERSION").write_text("4882263142560b77\n")
    assert status.get_status()["version"] == "4882263"


@pytest.mark.parametrize("games,age,state", [
    ([1, 2], timedelta(0), "ok"),
    ([], timedelta(0), "ok"),
    (None, timedelta(0), "fail"),
    ([1], timedelta(hours=27), "fail"),
])
def test_schedule(tracker, games, age, state):
    assert _check("Schedule")["state"] == "warn"
    tracker.record_schedule(games)
    with patch.object(status, "now", return_value=now() + age):
        assert _check("Schedule")["state"] == state


@pytest.mark.parametrize("minutes,state", [(1, "ok"), (6, "warn"), (11, "fail")])
def test_stuck_command(queue, minutes, state):
    queue.state = State.RUNNING
    queue.current = ("Post Highlight", now() - timedelta(minutes=minutes))
    assert _check("Posting queue")["state"] == state


def test_queue_stopped_during_a_game(queue):
    assert _check("Posting queue", [_game()])["state"] == "fail"
    queue.state = State.RUNNING
    assert _check("Posting queue", [_game()])["state"] == "ok"
    queue.state = State.STOPPED
    assert _check("Posting queue")["detail"] == "Idle"


@pytest.mark.parametrize("game,state", [
    (_game(), "ok"),
    (_game(alive=False, complete=True), "ok"),
    (_game(alive=False), "fail"),
    (_game(data_age=timedelta(minutes=3)), "warn"),
    (_game(data_age=timedelta(minutes=11)), "fail"),
    (_game(started=False, data_age=timedelta(minutes=11)), "ok"),
])
def test_games(game, state):
    assert _check("Games", [game])["state"] == state


def test_game_that_never_gets_data():
    game = _game(data_age=timedelta(minutes=11))
    game.last_data_at = None
    assert _check("Games", [game])["state"] == "fail"
    game.start_time = now()
    assert _check("Games", [game])["state"] == "ok"


def test_game_that_could_not_be_loaded():
    game = _game()
    game.game_data = None
    assert _check("Games", [game])["state"] == "fail"


def test_games_summary():
    games = [_game(), _game(started=False), _game(started=False), _game(False, True)]
    with patch.object(bot.threads, "get", return_value=games):
        assert status.get_status()["facts"][0]["value"] == "1 on now, 2 to come, 1 finished"


def test_posting_failures_are_counted_for_each_site(tracker):
    outputters = [MagicMock(), MagicMock()]
    outputters[0].name.return_value = "bluesky"
    outputters[1].name.return_value = "twitter"
    outputters[0].post_with_media.return_value = None
    outputters[1].post_with_media.return_value = {"id": "1"}
    skip = {"bluesky": False, "twitter": False}
    with patch.object(type(output_module.output), "outputters", outputters):
        assert _check("Bluesky")["state"] == "ok"
        for state in ("warn", "warn", "fail"):
            with patch.object(output_module, "_download_media_once", return_value="a.mp4"):
                output_module.post_with_media("text", "http://clip", skip)
            assert _check("Bluesky")["state"] == state
        assert _check("Twitter")["state"] == "ok"
        assert tracker.site("twitter").last_success is not None
        tracker.record_post("bluesky", True)
        assert _check("Bluesky")["state"] == "ok"
        with patch.object(output_module, "_download_media_once", return_value=None), \
             pytest.raises(output_module.MediaNotReady):
            output_module.post_with_media("text", "http://clip", skip)
        assert _check("Bluesky")["state"] == _check("Twitter")["state"] == "ok"


@pytest.mark.parametrize("minutes,alive,state", [
    (11, True, "ok"), (21, True, "warn"), (21, False, "ok")])
def test_clips(minutes, alive, state):
    assert _check("Clips", [_game()])["detail"] == "Not waiting for any"
    late = _game(alive=alive)
    late.parser.waiting_for_clip_since.return_value = now() - timedelta(minutes=minutes)
    assert _check("Clips", [_game(), late])["state"] == state


def test_errors_are_kept_newest_first(tracker):
    logger = logging.Logger("test")
    logger.addHandler(tracker)
    logger.warning("not an error")
    for number in range(MAX_ERRORS + 1):
        logger.error("error %d\nTraceback\n  File x\nKeyError: 'a'\n", number)
    errors = status.get_status()["errors"]
    assert len(errors) == MAX_ERRORS
    assert errors[0]["message"] == "error 20 KeyError: 'a'"


def test_current_command_is_cleared_even_if_it_fails(queue):
    seen = []

    def execute():
        seen.append(queue.current[0])
        raise ValueError

    command = MagicMock(execute=execute)
    command.name = "Bad"
    queue._execute(command) # pylint: disable=protected-access
    assert seen == ["Bad"] and queue.current is None
