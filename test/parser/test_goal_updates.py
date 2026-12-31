"""
Tests for detecting goal corrections and replying to the original posts.
These run the real Event, Highlight and ContentParser code against fake NHL payloads.
"""

from datetime import datetime, timezone
from unittest.mock import patch

import pytest

from src.command.post_highlight import PostHighlight
from src.command.post_reply import PostReply
from src.parser.content import ContentParser, MAXIMUM_HOLD_SECONDS

GAME = {
    "homeTeam": {"abbrev": "TBL", "commonName": {"default": "Lightning"}},
    "awayTeam": {"abbrev": "PHI", "commonName": {"default": "Flyers"}},
    "startTimeUTC": "2026-10-05T23:00:00Z",
    "gameType": 2,
}
IDS = {"bluesky": {"uri": "u", "cid": "c"}, "twitter": {"id": "1"}}


def _player(name: str) -> dict:
    first, last = name.split(" ")
    return {"firstName": {"default": first}, "lastName": {"default": last}}


def _goal(scorer="Porter Martone", assists=(), clip="100", time="07:22", home=2, away=1,
          strength="ev") -> dict:
    goal = {
        "highlightClip": clip, "homeScore": home, "awayScore": away, "timeInPeriod": time,
        "teamAbbrev": {"default": "PHI"}, "strength": strength,
        "assists": [_player(name) for name in assists],
    }
    if scorer is not None:
        goal.update(_player(scorer))
    return goal


class _Feed:
    """
    Drives a ContentParser with fake NHL data, recording the commands it enqueues.
    """

    def __init__(self) -> None:
        self.data: dict = {}
        self.commands: list = []
        self.parser = ContentParser(2026020040, datetime(2026, 10, 5, 23, tzinfo=timezone.utc))

    def poll(self, *goals, state="LIVE", times=1) -> list:
        """
        Poll the feed the given number of times and return the newly enqueued commands.
        """
        self.data = {**GAME, "gameState": state, "summary": {"scoring": [{
            "periodDescriptor": {"number": 2, "periodType": "REG"}, "goals": list(goals)}]}}
        before = len(self.commands)
        for _ in range(times):
            self.parser.parse()
        return self.commands[before:]

    def publish(self, *goals) -> None:
        """
        Poll once and mark every enqueued goal as posted.
        """
        for command in self.poll(*goals):
            assert isinstance(command, PostHighlight)
            command.highlight.post_id = dict(IDS)


@pytest.fixture(name="feed")
def _feed():
    feed = _Feed()

    def get_data(parser) -> None:
        parser.data = feed.data

    with patch("src.parser.parser.Parser.get_data", get_data), \
         patch("src.parser.content.command_queue.enqueue", feed.commands.append), \
         patch("src.parser.content.output.has_posted_today", return_value={"bluesky": False}):
        yield feed


def _reply_text(commands: list) -> str:
    assert len(commands) == 1
    assert isinstance(commands[0], PostReply)
    with patch("src.command.post_reply.output.reply") as reply:
        commands[0].execute()
    parents, text = reply.call_args.args
    assert parents == IDS
    return text


def test_scorer_change_replies_to_original_post(feed):
    feed.publish(_goal("Porter Martone", ["Tyson Foerster"]))
    text = _reply_text(feed.poll(_goal("Tyson Foerster", ["Nick Seeler", "Sean Couturier"]),
                                 times=5))
    assert "The goal is now being awarded to Tyson Foerster." in text
    assert "Assisted by Nick Seeler and Sean Couturier." in text


def test_added_assist_replies_once(feed):
    feed.publish(_goal(assists=["Nick Seeler"]))
    text = _reply_text(feed.poll(_goal(assists=["Nick Seeler", "Sean Couturier"]), times=5))
    assert "A secondary assist has been awarded to Sean Couturier." in text


def test_new_primary_assist_names_both_players(feed):
    feed.publish(_goal(assists=["Nick Seeler"]))
    text = _reply_text(feed.poll(_goal(assists=["Sean Couturier", "Nick Seeler"]), times=5))
    assert "Sean Couturier and Nick Seeler" in text


def test_second_correction_still_replies_to_original_post(feed):
    feed.publish(_goal())
    assert "Tyson Foerster" in _reply_text(feed.poll(_goal("Tyson Foerster"), times=3))
    assert "Nick Seeler" in _reply_text(feed.poll(_goal("Nick Seeler"), times=3))


def test_unchanged_goal_does_not_reply(feed):
    feed.publish(_goal(assists=["Nick Seeler"]))
    assert feed.poll(_goal(assists=["Nick Seeler"]), times=5) == []


def test_single_poll_glitch_does_not_reply(feed):
    feed.publish(_goal("Porter Martone"))
    assert feed.poll(_goal("Tyson Foerster")) == []
    assert feed.poll(_goal("Porter Martone"), times=3) == []
    assert feed.poll(_goal("Tyson Foerster")) == []


@pytest.mark.parametrize("blank", [_goal(None), _goal("Porter Martone", [])])
def test_data_disappearing_and_returning_does_not_reply(feed, blank):
    original = _goal("Porter Martone", ["Nick Seeler"])
    feed.publish(original)
    assert feed.poll(blank, times=3) == []
    assert feed.poll(original, times=3) == []


def test_strength_change_alone_does_not_reply(feed):
    feed.publish(_goal())
    assert feed.poll(_goal(strength="pp"), times=3) == []


@pytest.mark.parametrize("state", ["OVER", "FINAL", "OFF"])
def test_corrections_after_the_game_are_ignored(feed, state):
    feed.publish(_goal("Porter Martone"))
    assert feed.poll(_goal("Tyson Foerster"), state=state, times=5) == []


def test_goal_posted_before_a_restart_has_no_parent_so_does_not_reply(feed):
    feed.poll(_goal())[0].highlight.post_id = {"bluesky": None, "_duplicate": None}
    assert feed.poll(_goal("Tyson Foerster"), times=5) == []


def test_replaced_clip_is_the_same_goal_and_can_still_be_updated(feed):
    feed.publish(_goal(clip="100"))
    assert feed.poll(_goal(clip="200"), times=2) == []
    assert "Tyson Foerster" in _reply_text(feed.poll(_goal("Tyson Foerster", clip="200"),
                                                     times=3))


def test_different_goal_is_posted_as_a_new_highlight(feed):
    feed.publish(_goal(clip="100"))
    commands = feed.poll(_goal(clip="100"), _goal(clip="200", time="09:00", home=2, away=2))
    assert [type(command) for command in commands] == [PostHighlight]


def test_correction_while_queued_updates_the_pending_post(feed):
    command = feed.poll(_goal("Porter Martone"))[0]
    assert feed.poll(_goal("Tyson Foerster"), times=3) == []
    assert "Scored by Tyson Foerster" in command.highlight.get_post()


def test_correction_during_upload_replies_afterwards(feed):
    command = feed.poll(_goal("Porter Martone"))[0]
    command.highlight.is_pending = True
    assert feed.poll(_goal("Tyson Foerster"), times=3) == []
    command.highlight.is_pending = False
    command.highlight.post_id = dict(IDS)
    assert "Tyson Foerster" in _reply_text(feed.poll(_goal("Tyson Foerster"), times=3))


def test_partial_failure_retry_waits_then_keeps_existing_post_id(feed):
    highlight = feed.poll(_goal())[0].highlight
    highlight.post_id = {"twitter": {"id": "1"}, "bluesky": None, "_retry": None}
    with patch("src.parser.content.time.monotonic", return_value=100.0):
        highlight.retry_at = 160.0
        assert feed.poll(_goal(), times=3) == []
        highlight.retry_at = 100.0
        commands = feed.poll(_goal(), times=3)
    assert [type(command) for command in commands] == [PostHighlight]
    assert highlight.post_id == {"twitter": {"id": "1"}, "_queued": None}


def test_goal_without_a_clip_is_unposted(feed):
    posted, waiting = _goal(), _goal(clip="200", home=2, away=2)
    del waiting["highlightClip"]
    feed.publish(posted)
    assert not feed.parser.has_unposted_goals()
    feed.poll(posted, waiting, state="OFF")
    assert feed.parser.has_unposted_goals()


def test_late_clip_is_unposted_until_it_finishes_posting(feed):
    command = feed.poll(_goal(), state="OFF")[0]
    assert feed.parser.has_unposted_goals()
    command.highlight.post_id = {"bluesky": None, "twitter": {"id": "1"}, "_retry": None}
    assert feed.parser.has_unposted_goals()
    command.highlight.post_id = dict(IDS)
    assert not feed.parser.has_unposted_goals()


def test_goal_missing_from_the_feed_is_unposted(feed):
    feed.publish(_goal())
    feed.parser.data["homeTeam"] = {**GAME["homeTeam"], "score": 1}
    feed.parser.data["awayTeam"] = {**GAME["awayTeam"], "score": 1}
    assert feed.parser.has_unposted_goals()
    feed.parser.data["awayTeam"]["score"] = 0
    assert not feed.parser.has_unposted_goals()


def test_failed_request_is_assumed_to_have_unposted_goals(feed):
    feed.parser.data = {}
    assert feed.parser.has_unposted_goals()


FIRST  = _goal(clip="100", home=1, away=0)
SECOND = _goal(clip="200", time="09:00", home=1, away=1)
THIRD  = _goal(clip="300", time="11:00", home=2, away=1)
NOT_READY = {"_retry": None}


@pytest.fixture(name="clock")
def _clock():
    with patch("src.parser.content.time.monotonic", return_value=1000.0) as clock:
        yield clock


def _clips(commands: list) -> list:
    return [command.highlight.id for command in commands]


def test_goals_are_posted_in_order(feed):
    first = feed.poll(FIRST, SECOND, THIRD, times=3)
    assert _clips(first) == [100]
    first[0].highlight.post_id = dict(IDS)
    second = feed.poll(FIRST, SECOND, THIRD, times=3)
    assert _clips(second) == [200]
    second[0].highlight.post_id = dict(IDS)
    assert _clips(feed.poll(FIRST, SECOND, THIRD, times=3)) == [300]


def test_late_clip_only_holds_up_later_goals_for_so_long(feed, clock):
    late = feed.poll(FIRST)[0].highlight
    late.post_id, late.retry_at = dict(NOT_READY), 99999.0

    # The time starts when there is something to hold up, not when the clip was first missing
    clock.return_value += MAXIMUM_HOLD_SECONDS * 2
    assert feed.poll(FIRST, SECOND) == []
    clock.return_value += MAXIMUM_HOLD_SECONDS - 1
    assert feed.poll(FIRST, SECOND) == []
    clock.return_value += 1
    second = feed.poll(FIRST, SECOND)
    assert _clips(second) == [200]
    second[0].highlight.post_id = dict(IDS)

    # It has used up its time, so the next goal does not wait for it, but it is still posted
    third = feed.poll(FIRST, SECOND, THIRD)
    assert _clips(third) == [300]
    third[0].highlight.post_id = dict(IDS)
    late.retry_at = 0.0
    assert _clips(feed.poll(FIRST, SECOND, THIRD)) == [100]


def test_goal_whose_clip_is_not_listed_yet_also_holds_up_later_goals(feed, clock):
    unlisted = {key: value for key, value in FIRST.items() if key != "highlightClip"}
    assert feed.poll(unlisted, SECOND, times=2) == []
    assert _clips(feed.poll(FIRST, SECOND)) == [100]
    clock.return_value += MAXIMUM_HOLD_SECONDS
    assert _clips(feed.poll(FIRST, SECOND)) == [200]


def test_goal_posted_to_one_site_does_not_hold_up_later_goals(feed):
    partial = feed.poll(FIRST)[0].highlight
    partial.post_id, partial.retry_at = {"twitter": {"id": "1"}, "_retry": None}, float("inf")
    assert _clips(feed.poll(FIRST, SECOND)) == [200]


def test_held_goal_is_unposted_and_uses_the_latest_details(feed):
    first = feed.poll(FIRST, SECOND, state="OFF")[0].highlight
    first.post_id = dict(IDS)
    assert feed.parser.has_unposted_goals()
    corrected = _goal("Tyson Foerster", clip="200", time="09:00", home=1, away=1)
    commands = feed.poll(FIRST, corrected, state="OFF")
    assert "Scored by Tyson Foerster" in commands[0].highlight.get_post()


def test_longest_wait_for_a_clip_is_reported(feed):
    highlight = feed.poll(FIRST)[0].highlight
    assert feed.parser.waiting_for_clip_since() is None
    highlight.waiting_for_clip_since = datetime(2026, 10, 5, tzinfo=timezone.utc)
    assert feed.parser.waiting_for_clip_since() == highlight.waiting_for_clip_since
    highlight.post_id = {"_duplicate": None}
    assert feed.parser.waiting_for_clip_since() is None
