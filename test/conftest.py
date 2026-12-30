"""
Shared test configuration.

CI runs these tests with real Twitter credentials, and importing src.output connects to Twitter.
Block all network access before anything is imported so that a test can never send a real post.
"""

import socket

import requests


def _blocked(*_args, **_kwargs):
    raise requests.exceptions.ConnectionError("Network access is blocked during tests")


requests.sessions.Session.request = _blocked  # type: ignore[method-assign]
socket.create_connection = _blocked  # type: ignore[assignment]
