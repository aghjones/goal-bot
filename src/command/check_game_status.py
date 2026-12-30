"""
This module defines the Game Status Check command.
"""

from typing import List

from src.command.command import Command, Priority
from src.command.command_queue import command_queue
from src.game_thread import GameThread

# pylint: disable=too-few-public-methods
class CheckGameStatus(Command):
    """
    This class defines the Post Highlight command.
    """

    def __init__(self, threads : List[GameThread]):
        super().__init__("Check Game Status", Priority.NORMAL)
        self.threads : List[GameThread] = threads


    def execute(self) -> None:
        """
        Execute the command.
        """
        if len(self.threads) > 0:
            for thread in self.threads:
                # A game that has not started cannot be over, so skip the API call.
                if not thread.has_started() or not thread.is_game_over():
                    return
                # Highlights can still be found for a while after the game. Stopping before the
                # thread finishes would hold them until the queue restarts the next morning.
                if thread.is_alive():
                    return
            command_queue.stop()
