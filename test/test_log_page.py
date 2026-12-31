"""
Tests for the log page and the token that protects it.
"""

import pytest
from flask import Flask

from src import log_page

GOOD = {"Authorization": "Bearer secret"}


@pytest.fixture(name="client")
def _client(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DASHBOARD_TOKEN", "secret")
    (tmp_path / "bot.log").write_bytes("today é\n".encode())
    (tmp_path / "bot.log.1").write_bytes(b"yesterday\n")
    app = Flask(__name__)
    log_page.register_log_route(app)
    return app.test_client()


@pytest.mark.parametrize("headers", [
    {}, {"Authorization": "secret"}, {"Authorization": "Bearer wrong"}, {"Authorization": "Bearer "},
    {"Authorization": "Bearer secr\xe9t"},
])
def test_wrong_token_is_refused(client, headers):
    response = client.get("/logs", headers=headers)
    assert response.status_code == 403
    assert b"today" not in response.data


@pytest.mark.parametrize("token", [None, "", " "])
def test_nobody_is_allowed_without_a_configured_token(client, monkeypatch, token):
    if token is None:
        monkeypatch.delenv("DASHBOARD_TOKEN")
    else:
        monkeypatch.setenv("DASHBOARD_TOKEN", token)
    for headers in ({}, GOOD, {"Authorization": "Bearer "}, {"Authorization": "Bearer"}):
        assert client.get("/logs", headers=headers).status_code == 403


def test_current_and_previous_logs(client):
    response = client.get("/logs", headers=GOOD)
    assert response.text == "today é\n"
    assert response.mimetype == "text/plain"
    assert client.get("/logs?previous=1", headers=GOOD).text == "yesterday\n"


def test_missing_log_is_empty(client, tmp_path):
    (tmp_path / "bot.log.1").unlink()
    response = client.get("/logs?previous=1", headers=GOOD)
    assert (response.status_code, response.text) == (200, "")


def test_long_log_is_cut_at_a_complete_line(tmp_path):
    file = tmp_path / "long.log"
    file.write_bytes(b"first\nsecond\nthird\n")
    assert log_page.read_end(str(file), 9) == "third\n"
    assert log_page.read_end(str(file), 19) == "first\nsecond\nthird\n"
