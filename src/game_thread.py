"""
This module defines the GameThread class.
"""

import traceback
from datetime import datetime, timedelta, timezone
from threading import Thread
from typing import Optional
import pause

from src.data.game_data import GameData
from src.data.game_state import GameState
from src.parser.content import ContentParser
from src.parser.game_data import GameDataParser
from src.parser.game_state import GameStateParser
from src.logger import log

# How long to wait for unposted goals once a game is official. The NHL can take a long time to
# publish a clip, particularly for shootout winners.
POSTGAME_MAXIMUM = timedelta(hours = 2)

class GameThread(Thread):
    """
    This class extends the Thread class to provide a custom thread used to track a game that is
    currently in progress.
    """

    def __init__(self, game_id : int) -> None:
        self.game_id    : int                = game_id
        self.game_data  : Optional[GameData] = GameDataParser(self.game_id).parse()
        self.start_time : datetime           = datetime.now(timezone.utc)
        self.parser     : ContentParser      = ContentParser(self.game_id, self.start_time)
        self.is_complete  : bool               = False # Set when we finish following the game
        self.last_data_at : Optional[datetime] = None
        Thread.__init__(self)


    def __str__(self) -> str:
        return "GameThread(" + str(self.game_id) + ")"


    def has_started(self) -> bool:
        """
        Return a boolean indicating whether or not the game's scheduled start time has passed.
        If the start time is unknown, assume it has started so the game state is still polled.
        """
        if self.game_data is None:
            return True
        return datetime.now(timezone.utc) >= self.game_data.date


    def is_game_over(self) -> bool:
        """
        Return a boolean indicating whether or not the game is over.
        """
        state     : GameState = GameStateParser(self.game_id).parse()
        game_over : bool = state == GameState.OFFICIAL
        return game_over


    def _is_finished(self) -> bool:
        """
        Return whether or not the game is over, assuming that it is not if the check fails.
        """
        try:
            return self.is_game_over()
        except Exception: # pylint: disable=broad-exception-caught
            self._log_exception("checking the game state")
            return False


    def _parse(self) -> None:
        """
        Parse the highlights. A failure must not end the thread, since that would stop us from
        posting the rest of the goals in this game.
        """
        try:
            self.parser.parse()
            if self.parser.data:
                self.last_data_at = datetime.now(timezone.utc)
        except Exception: # pylint: disable=broad-exception-caught
            self._log_exception("parsing highlights")


    def _parse_postgame(self) -> None:
        """
        Continue parsing after the game has ended, until every goal has been posted or we run out
        of time.
        """
        end_time : datetime = datetime.now(timezone.utc) + POSTGAME_MAXIMUM

        while datetime.now(timezone.utc) < end_time:
            self._parse()
            if not self.parser.has_unposted_goals():
                return
            pause.seconds(5)

        log.warning("Game " + str(self.game_id) + ": Gave up waiting for unposted goals.")


    def _log_exception(self, action : str) -> None:
        """
        Log the exception that is currently being handled.
        """
        log.error("Game " + str(self.game_id) + ": Exception while " + action + ":\n"
                  + traceback.format_exc())


    def run(self) -> None:
        """
        Continuously parse the highlights for this game while it is in progress.
        """
        if self.game_data is not None:
            log.info("Game " + str(self.game_id) + ": Pausing until " + str(self.game_data.date))
            pause.until(self.game_data.date)
            log.info("Game " + str(self.game_id) + ": The game is live.")
            while not self._is_finished():
                self._parse()
                pause.seconds(5)
            log.info("Game " + str(self.game_id) + ": The game is over.")

            # Continue checking for late highlights after the game has ended
            self._parse_postgame()
            self.is_complete = True
            log.info("Game " + str(self.game_id) + ": Parsing complete.")

        else:
            log.error("Could not retrieve game data for game: " + str(self.game_id))
