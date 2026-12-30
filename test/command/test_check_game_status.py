"""
Unit tests for the CheckGameStatus command.
"""

import unittest
from unittest.mock import MagicMock, patch

from src.command.check_game_status import CheckGameStatus


def _thread(started: bool, over: bool, alive: bool = False) -> MagicMock:
    thread = MagicMock()
    thread.has_started.return_value = started
    thread.is_game_over.return_value = over
    thread.is_alive.return_value = alive
    return thread


class TestCheckGameStatus(unittest.TestCase):
    @patch("src.command.check_game_status.command_queue")
    def test_unstarted_game_skips_api_call(self, queue_mock):
        thread = _thread(started=False, over=False)

        CheckGameStatus([thread]).execute()

        thread.is_game_over.assert_not_called()
        queue_mock.stop.assert_not_called()

    @patch("src.command.check_game_status.command_queue")
    def test_started_game_in_progress_keeps_running(self, queue_mock):
        thread = _thread(started=True, over=False)

        CheckGameStatus([thread]).execute()

        thread.is_game_over.assert_called_once()
        queue_mock.stop.assert_not_called()

    @patch("src.command.check_game_status.command_queue")
    def test_all_games_over_stops_queue(self, queue_mock):
        threads = [_thread(started=True, over=True), _thread(started=True, over=True)]

        CheckGameStatus(threads).execute()

        queue_mock.stop.assert_called_once()

    @patch("src.command.check_game_status.command_queue")
    def test_queue_keeps_running_while_a_finished_game_is_still_parsed(self, queue_mock):
        # Stopping here would hold any late highlight until the next morning.
        CheckGameStatus([_thread(started=True, over=True, alive=True)]).execute()

        queue_mock.stop.assert_not_called()


if __name__ == "__main__":
    unittest.main()
