"""
This module defines the status page, which is read by the monitoring dashboard.

Unlike the health check, this never waits for the command queue, so it answers right away even
while a goal is being posted.
"""

import os
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from src import bot
from src.access import dashboard_only
from src.command.command_queue import command_queue, State
from src.game_thread import GameThread
from src.output.output import output
from src.tracker import tracker, now

OK   : str = "ok"
WARN : str = "warn"
FAIL : str = "fail"

VERSION_FILE : str = "VERSION" # Written by the deploy job

# The schedule is checked at 7 AM every day, so anything older than this means a day was missed.
SCHEDULE_MAX_AGE = timedelta(hours=26)

# Posting one goal normally takes about a minute.
COMMAND_WARN = timedelta(minutes=5)
COMMAND_FAIL = timedelta(minutes=10)

# Game data is normally read every five seconds.
GAME_DATA_WARN = timedelta(minutes=2)
GAME_DATA_FAIL = timedelta(minutes=10)

# New clips are usually ready within a few minutes, but can take over ten.
CLIP_WARN = timedelta(minutes=20)

POST_FAILURES_FAIL : int = 3

Check = Dict[str, str]


def _check(name : str, state : str, detail : str) -> Check:
    return {"name": name, "state": state, "detail": detail}


def _iso(time : Optional[datetime]) -> Optional[str]:
    return None if time is None else time.isoformat(timespec="seconds")


def _minutes(age : timedelta) -> str:
    return str(int(age.total_seconds() // 60)) + " min"


def _by_age(age : timedelta, warn : timedelta, fail : timedelta) -> str:
    if age >= fail:
        return FAIL
    return WARN if age >= warn else OK


def _version() -> str:
    if not os.path.exists(VERSION_FILE):
        return "dev"
    with open(VERSION_FILE, encoding="utf-8") as file:
        return file.read().strip()[:7]


def _schedule_check() -> Check:
    """
    Check that today's schedule was found.
    """
    name   = "Schedule"
    record = tracker.schedule
    if record is None:
        return _check(name, WARN, "Not checked yet")
    if record.games is None:
        return _check(name, FAIL, "Could not get today's games, so none will be posted")
    if now() - record.time > SCHEDULE_MAX_AGE:
        return _check(name, FAIL, "Not checked in over a day")
    return _check(name, OK, "Games found: " + str(record.games))


def _queue_check(games : List[GameThread]) -> Check:
    """
    Check that the command queue is not stuck.
    """
    name    = "Posting queue"
    current = command_queue.current
    if current is not None:
        age   = now() - current[1]
        state = _by_age(age, COMMAND_WARN, COMMAND_FAIL)
        text  = "Busy with: " + current[0]
        return _check(name, state, text if state == OK else text + " for " + _minutes(age))
    if command_queue.state != State.RUNNING and any(game.is_alive() for game in games):
        return _check(name, FAIL, "Stopped while games are being followed")
    return _check(name, OK, "Ready" if command_queue.state == State.RUNNING else "Idle")


def _games_check(games : List[GameThread]) -> Check:
    """
    Check that every game is being followed, and that we can still read its data.
    """
    name    = "Games"
    problem = _check(name, OK, "All games are being followed" if games else "Nothing to follow")
    for game in games:
        label = "Game " + str(game.game_id)
        if game.game_data is None:
            return _check(name, FAIL, label + " could not be loaded")
        if game.ident is not None and not game.is_alive() and not game.is_complete:
            return _check(name, FAIL, label + " stopped being followed early")
        if game.is_alive() and game.has_started():
            age   = now() - (game.last_data_at or max(game.game_data.date, game.start_time))
            state = _by_age(age, GAME_DATA_WARN, GAME_DATA_FAIL)
            if state == FAIL or (state == WARN and problem["state"] == OK):
                problem = _check(name, state, label + " has had no data for " + _minutes(age))
    return problem


def _clips_check(games : List[GameThread]) -> Check:
    """
    Check that goal clips can be downloaded. It is normal to wait a while for a new clip, so this
    is never treated as a failure.
    """
    name    = "Clips"
    waiting = [since for since in (game.parser.waiting_for_clip_since() for game in games
                                   if game.is_alive()) if since is not None]
    if not waiting:
        return _check(name, OK, "Not waiting for any")
    age = now() - min(waiting)
    return _check(name, WARN if age >= CLIP_WARN else OK,
                  "Waiting for a clip for " + _minutes(age))


def _site_check(site : str) -> Check:
    """
    Check that posting to a site works.
    """
    name   = site.capitalize()
    record = tracker.site(site)
    if record.consecutive_failures > 0:
        state = FAIL if record.consecutive_failures >= POST_FAILURES_FAIL else WARN
        return _check(name, state, "Failed attempts in a row: " + str(record.consecutive_failures))
    if record.last_success is None:
        return _check(name, OK, "Nothing posted since the last restart")
    return _check(name, OK, "Last post succeeded")


def _games_summary(games : List[GameThread]) -> str:
    """
    Describe today's games.
    """
    if not games:
        return "None in progress or to come"
    finished = sum(1 for game in games if game.is_complete)
    waiting  = sum(1 for game in games if not game.is_complete and not game.has_started())
    counts   = [(len(games) - finished - waiting, "on now"), (waiting, "to come"),
                (finished, "finished")]
    return ", ".join(str(count) + " " + label for count, label in counts if count > 0)


def get_status() -> Dict[str, Any]:
    """
    Return the current status of the bot.
    """
    games = list(bot.threads.get())
    sites = [outputter.name() for outputter in output.outputters]
    facts : List[Dict[str, Optional[str]]] = [{"label": "Games today",
                                               "value": _games_summary(games)}]
    for site in sites:
        facts.append({"label": "Last " + site.capitalize() + " post",
                      "time": _iso(tracker.site(site).last_success)})

    return {
        "version": _version(),
        "started_at": _iso(tracker.started_at),
        "checks": [_schedule_check(), _games_check(games), _queue_check(games),
                   _clips_check(games)]
                  + [_site_check(site) for site in sites],
        "facts": facts,
        "errors": [{"time": _iso(error.time), "message": error.message}
                   for error in tracker.errors()],
    }


def get_up() -> Tuple[str, int]:
    """
    Return only whether the bot has a problem. This page is public, for uptime monitoring services,
    so it must not say what the problem is.
    """
    if any(check["state"] == FAIL for check in get_status()["checks"]):
        return "Problem", 503
    return "OK", 200


def register_status_route(app) -> None:
    """
    Register the status pages on the given Flask app.
    """
    app.add_url_rule("/status", endpoint="status", view_func=dashboard_only(get_status))
    app.add_url_rule("/up", endpoint="up", view_func=get_up)
