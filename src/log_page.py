"""
This module defines the page that the monitoring dashboard reads the log from.
"""

import os

from flask import Response, request

from src.access import dashboard_only
from src.logger import LOG_FILE

MAX_LOG_BYTES : int = 1_000_000


def read_end(path : str, max_bytes : int = MAX_LOG_BYTES) -> str:
    """
    Return the end of a file, starting from a complete line.
    """
    if not os.path.exists(path):
        return ""
    with open(path, "rb") as file:
        start = max(0, os.path.getsize(path) - max_bytes)
        file.seek(start)
        data = file.read(max_bytes)
    if start > 0:
        data = data.partition(b"\n")[2]
    return data.decode("utf-8", errors="replace")


@dashboard_only
def logs() -> Response:
    """
    Return the current log, or the one before it. A new log is started every morning.
    """
    path = LOG_FILE + ".1" if request.args.get("previous") == "1" else LOG_FILE
    return Response(read_end(path), mimetype="text/plain")


def register_log_route(app) -> None:
    """
    Register the log page on the given Flask app.
    """
    app.add_url_rule("/logs", endpoint="logs", view_func=logs)
