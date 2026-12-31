"""
This module keeps track of what the bot has done recently, so that it can be shown on the status
page. Everything here is in memory and starts empty when the bot restarts.
"""

import logging
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from threading import Lock
from typing import Deque, Dict, List, Optional

MAX_ERRORS         : int = 20
MAX_MESSAGE_LENGTH : int = 300


@dataclass(frozen=True)
class ErrorRecord:
    """
    An error that was logged.
    """
    time    : datetime
    message : str


@dataclass(frozen=True)
class SiteRecord:
    """
    The recent posting history for one site.
    """
    last_success         : Optional[datetime] = None
    last_failure         : Optional[datetime] = None
    consecutive_failures : int = 0


@dataclass(frozen=True)
class ScheduleRecord:
    """
    The result of the latest schedule check.
    """
    time  : datetime
    games : Optional[int] # None if the request failed


def now() -> datetime:
    """
    Return the current time in UTC.
    """
    return datetime.now(timezone.utc)


class Tracker(logging.Handler):
    """
    This class records recent activity. It is also a log handler, which is how it collects errors.
    """

    def __init__(self) -> None:
        super().__init__(logging.ERROR)
        self.started_at : datetime = now()
        self.schedule   : Optional[ScheduleRecord] = None
        self._data_lock : Lock = Lock()
        self._errors    : Deque[ErrorRecord] = deque(maxlen=MAX_ERRORS)
        self._sites     : Dict[str, SiteRecord] = {}


    def emit(self, record : logging.LogRecord) -> None:
        """
        Record an error. Only the first and last lines are kept, since the last line of a
        traceback is the one that says what went wrong.
        """
        lines   = [line.strip() for line in record.getMessage().splitlines() if line.strip()]
        message = " ".join(lines[:1] + lines[1:][-1:])[:MAX_MESSAGE_LENGTH]
        with self._data_lock:
            self._errors.append(ErrorRecord(now(), message))


    def record_schedule(self, games : Optional[List[int]]) -> None:
        """
        Record the result of a schedule check.
        """
        self.schedule = ScheduleRecord(now(), None if games is None else len(games))


    def record_post(self, site : str, success : bool) -> None:
        """
        Record an attempt to post to a site.
        """
        with self._data_lock:
            previous = self._sites.get(site, SiteRecord())
            if success:
                self._sites[site] = SiteRecord(now(), previous.last_failure, 0)
            else:
                self._sites[site] = SiteRecord(previous.last_success, now(),
                                               previous.consecutive_failures + 1)


    def errors(self) -> List[ErrorRecord]:
        """
        Return the recent errors, newest first.
        """
        with self._data_lock:
            return list(reversed(self._errors))


    def site(self, name : str) -> SiteRecord:
        """
        Return the posting history for a site.
        """
        with self._data_lock:
            return self._sites.get(name, SiteRecord())


tracker = Tracker()
logging.getLogger().addHandler(tracker)
