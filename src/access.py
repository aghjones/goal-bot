"""
This module restricts pages to the monitoring dashboard.
"""

import functools
import hmac
import os
from typing import Any, Callable

from flask import abort, request

TOKEN_VARIABLE : str = "DASHBOARD_TOKEN"


def dashboard_only(view : Callable[[], Any]) -> Callable[[], Any]:
    """
    Only allow requests that send the dashboard's token. If no token has been configured then
    nobody is allowed, so that a missing setting can never make a page public.
    """
    @functools.wraps(view)
    def wrapper() -> Any:
        token    = os.getenv(TOKEN_VARIABLE, "").strip()
        provided = request.headers.get("Authorization", "")
        if not token or not hmac.compare_digest(provided.encode(), ("Bearer " + token).encode()):
            abort(403)
        return view()
    return wrapper
