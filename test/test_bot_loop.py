"""
Tests for the daily loop, status polling and one-shot runs.
"""

from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

import pytest

from src import bot
from src.command.check_game_status import CheckGameStatus
from src.command.command_queue import Shutdown, State

DAY = datetime(2026, 12, 20)


class _Stop(Exception):
    pass


def _run_loop(now, morning):
    """
    Run the loop from DAY until it waits, and return how many days were checked.
    """
    with patch.object(bot, "schedule") as schedule, \
         patch.object(bot.output, "start_day") as start_day, \
         patch.object(bot, "wait_until_morning", side_effect=_Stop):
        schedule.get_current_date.side_effect = [DAY, now.replace(hour=0), DAY + timedelta(days=1),
                                                 DAY + timedelta(days=1)]
        schedule.get_current_time.return_value = now
        schedule.get_morning.return_value = morning
        schedule.get_todays_games.return_value = []
        with pytest.raises(_Stop):
            bot.check_for_updates()
        assert start_day.call_count == schedule.get_todays_games.call_count
        return schedule.get_todays_games.call_count


def test_waits_when_finished_before_the_next_morning():
    tomorrow = DAY + timedelta(days=1)
    assert _run_loop(DAY.replace(hour=23), DAY.replace(hour=7)) == 1
    assert _run_loop(tomorrow.replace(hour=1), tomorrow.replace(hour=7)) == 1


def test_does_not_skip_a_day_when_finished_after_the_next_morning():
    tomorrow = DAY + timedelta(days=1)
    assert _run_loop(tomorrow.replace(hour=8), tomorrow.replace(hour=7)) == 2


def test_status_is_checked_until_the_threads_are_cleared():
    with patch.object(bot, "threads") as threads, patch.object(bot, "pause"), \
         patch.object(bot, "command_queue") as queue:
        threads.is_empty.side_effect = [False, True]
        bot.check_game_status()
    assert isinstance(queue.enqueue.call_args.args[0], CheckGameStatus)


def test_health_check():
    with patch.object(bot, "command_queue") as queue:
        queue.state = State.STOPPED
        assert bot.check_health()
        queue.state = State.RUNNING
        assert not bot.check_health(0.01)
        queue.enqueue.side_effect = lambda command: command.execute()
        assert bot.check_health(0.01)


def test_run_for_date():
    with patch.object(bot, "schedule") as schedule, patch.object(bot, "ContentParser") as parser, \
         patch.object(bot, "command_queue") as queue, patch.object(bot, "output", MagicMock()):
        schedule.date_to_string.return_value = "date"
        schedule.get_games_for_date.return_value = None
        bot.run_for_date(DAY)
        queue.start.assert_not_called()
        schedule.get_games_for_date.return_value = [1, 2]
        bot.run_for_date(DAY)
    assert parser.return_value.parse.call_count == 2
    assert isinstance(queue.enqueue.call_args.args[0], Shutdown)
    queue.start.assert_called_once_with()
