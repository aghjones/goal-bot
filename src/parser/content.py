"""
This module handles parsing of the JSON content data.
"""

import time
from datetime import datetime
from typing import Any, Dict, List, Optional

from src.command.command_queue import command_queue
from src.command.post_highlight import PostHighlight
from src.command.post_reply import PostReply
from src.data.highlight import Highlight
from src.highlight_list import HighlightList
from src.logger import log
from src.output import output
from src.parser.parser import Parser
from src.utils import strip_text

GAME_CENTER_URL : str = "https://api-web.nhle.com/v1/gamecenter/"

# Goal corrections are only posted while the game is in one of these states.
IN_PROGRESS_STATES = ("LIVE", "CRIT")

# Goals are posted in order, but a goal that isn't ready can only hold up the later goals in its
# game for this long in total.
MAXIMUM_HOLD_SECONDS : float = 5 * 60

class ContentParser(Parser):
    """
    This class defines the parser for the live feed data.
    """

    def __init__(self, game_id : int, start_time : datetime):
        super().__init__(game_id, "/landing", GAME_CENTER_URL)
        self.game_id        : int = game_id
        self.highlight_list : HighlightList = HighlightList()
        self.start_time     : datetime = start_time
        self.unconfirmed_updates : Dict[int, str] = {}
        # When each goal first held up a later one, by goal number
        self.holding_since : Dict[int, float] = {}


    def _must_wait(self, highlight: Highlight, unposted: List[int]) -> bool:
        """
        Return whether a goal that is ready to post should wait for the earlier unposted goals.
        """
        current = time.monotonic()
        waiting_for = []
        for goal_number in unposted:
            if goal_number not in self.holding_since:
                log.info("Highlight " + str(highlight.id) + " is waiting for goal "
                         + str(goal_number) + " of game " + str(self.game_id))
                self.holding_since[goal_number] = current
            if current - self.holding_since[goal_number] < MAXIMUM_HOLD_SECONDS:
                waiting_for.append(goal_number)
        return len(waiting_for) > 0


    def _process_new_highlight(self, highlight: Highlight, unposted: List[int]) -> None:
        """
        Process a newly discovered highlight, given the earlier goals that are not posted yet.
        """
        log.info("Adding highlight to list: " + str(highlight.id))
        self.highlight_list.add(highlight)

        if highlight.event is not None:
            if self._must_wait(highlight, unposted):
                return
            highlight.post_id = {"_queued": None}
            command_queue.enqueue(PostHighlight(highlight))
        else:
            log.error("Highlight event is none. Could not enqueue.")


    def _process_existing_highlight(self, highlight: Highlight, previous: Highlight,
                                    unposted: List[int]) -> None:
        """
        Process an existing highlight (post, retry or update), given the earlier goals that are not
        posted yet.
        """
        if self._is_post_terminal(previous):
            self._process_update(highlight, previous)
            return

        if previous.is_pending:
            return

        # Nothing has been published yet, so make sure that we post the latest details.
        posted = self._posted_ids(previous)
        if not posted and highlight.event is not None:
            previous.event = highlight.event

        if "_queued" in previous.post_id or time.monotonic() < previous.retry_at:
            return

        # Check if ready for retry
        retry_text: Optional[str] = previous.get_post()
        if retry_text is not None and self._is_duplicate_on_all_outputs(retry_text):
            log.info("Highlight " + str(highlight.id) + " has already been posted: "
                     + strip_text(retry_text))
            previous.post_id = {**posted, "_duplicate": None}
            return

        if not posted and self._must_wait(previous, unposted):
            return

        log.info("Queueing highlight post: " + str(highlight.id))
        previous.post_id = {**posted, "_queued": None}
        command_queue.enqueue(PostHighlight(previous))


    def _process_update(self, highlight: Highlight, previous: Highlight) -> None:
        """
        Reply to the original posts when the details of a goal are corrected during the game.

        The stored event is always the version that was last published. It is only replaced when a
        reply is sent, so data that disappears and then comes back does not cause a reply.
        """
        if self.data.get("gameState") not in IN_PROGRESS_STATES:
            return

        if highlight.event is None or previous.event is None or not self._posted_ids(previous):
            return

        text: Optional[str] = None
        if highlight.event != previous.event:
            text = highlight.get_reply(previous.event)

        if text is None:
            self.unconfirmed_updates.pop(highlight.id, None)
            return

        # Wait until the same correction is seen twice in a row, in case of a momentary glitch.
        if self.unconfirmed_updates.get(highlight.id) != text:
            self.unconfirmed_updates[highlight.id] = text
            return

        log.info("Updating existing highlight: " + str(highlight.id))
        del self.unconfirmed_updates[highlight.id]
        highlight.post_id = previous.post_id
        self.highlight_list.update(highlight)
        command_queue.enqueue(PostReply(highlight, previous))


    def _find_existing(self, highlight: Highlight) -> Optional[Highlight]:
        """
        Return the stored highlight for this goal, or None if this is a new goal.
        """
        previous = self.highlight_list.get(highlight.id)
        if previous is None:
            previous = self.highlight_list.find_same_goal(highlight)
            if previous is not None:
                log.info("Highlight " + str(previous.id) + " was replaced by " + str(highlight.id))
                previous.id = highlight.id
                self.highlight_list.add(previous)
        return previous


    def parse(self) -> None:
        """
        Parse the content page for the current game to determine if there are any new
        highlights to post.
        """

        self.get_data()

        if self.data is None:
            return

        scoring_data = self.data.get("summary", {}).get("scoring", None)

        if scoring_data is None:
            return

        unposted: List[int] = []
        for period in scoring_data:
            for goal in period.get("goals", {}):

                if "highlightClip" not in goal:
                    unposted.append(self._goal_number(goal))
                    continue

                try:
                    highlight : Highlight = Highlight(self.game_id, goal)
                except (KeyError, TypeError, ValueError) as exc:
                    log.warning("Skipping malformed goal payload: " + str(exc))
                    continue

                previous = self._find_existing(highlight)
                if previous is None:
                    self._process_new_highlight(highlight, unposted)
                    previous = highlight
                else:
                    self._process_existing_highlight(highlight, previous, unposted)

                if not self._is_post_terminal(previous) and not self._posted_ids(previous):
                    unposted.append(self._goal_number(goal))


    def waiting_for_clip_since(self) -> Optional[datetime]:
        """
        Return when we started waiting for the clip that has taken the longest to become ready, or
        None if we aren't waiting for any.
        """
        times = [highlight.waiting_for_clip_since
                 for highlight in list(self.highlight_list.highlights.values())
                 if highlight.waiting_for_clip_since is not None
                 and not self._is_post_terminal(highlight)]
        return min(times, default=None)


    @staticmethod
    def _goal_number(goal: Dict[str, Any]) -> int:
        """
        Return the position of this goal in the game, starting from one.
        """
        return int(goal.get("homeScore", 0)) + int(goal.get("awayScore", 0))


    def has_unposted_goals(self) -> bool:
        """
        Return whether any goal is missing from the feed, is still waiting for its clip or has not
        finished posting.
        If the latest request failed then we can't tell, so assume that there is one.
        """
        if not self.data:
            return True

        goals = [goal for period in self.data.get("summary", {}).get("scoring") or []
                 for goal in period.get("goals", [])]
        final_score = sum(self.data.get(team, {}).get("score", 0)
                          for team in ("homeTeam", "awayTeam"))

        if len(goals) < final_score or any("highlightClip" not in goal for goal in goals):
            return True

        return any(not self._is_post_terminal(highlight)
                   for highlight in self.highlight_list.highlights.values())


    @staticmethod
    def _is_post_terminal(highlight: Highlight) -> bool:
        """
        Return True when this highlight should not be retried.
        Successful posts and duplicate posts are terminal.
        """
        if "_queued" in highlight.post_id or "_retry" in highlight.post_id:
            return False

        if "_duplicate" in highlight.post_id:
            return True

        if (
            len(highlight.post_id) > 0
            and all(not key.startswith("_") for key in highlight.post_id.keys())
            and all(post_id is None for post_id in highlight.post_id.values())
        ):
            return True

        for post_id in highlight.post_id.values():
            if post_id is not None:
                return True
        return False


    @staticmethod
    def _posted_ids(highlight: Highlight) -> Dict[str, Optional[Dict[str, str]]]:
        """
        Return the IDs of the posts that have been published for this highlight.
        """
        return {name: post_id for name, post_id in highlight.post_id.items()
                if post_id is not None}


    @staticmethod
    def _is_duplicate_on_all_outputs(text: str) -> bool:
        """
        Return True when all configured outputs already posted this text today.
        """
        duplicate_status = output.has_posted_today(text)
        return len(duplicate_status) > 0 and all(duplicate_status.values())
