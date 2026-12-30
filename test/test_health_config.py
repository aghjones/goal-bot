"""
Tests for the health check configuration and endpoint.
"""

from unittest.mock import patch

import pytest

from src import health
from src.config.health import load_health_config


def test_defaults_and_overrides(monkeypatch):
    for name in ("TIMEOUT_SECONDS", "WATCHDOG_ENABLED", "WATCHDOG_FAILURES"):
        monkeypatch.delenv("HEALTH_" + name, raising=False)
    config = load_health_config()
    assert (config.timeout_seconds, config.watchdog_enabled, config.watchdog_failures) == (
        90.0, False, 3)
    monkeypatch.setenv("HEALTH_TIMEOUT_SECONDS", "5.5")
    monkeypatch.setenv("HEALTH_WATCHDOG_FAILURES", "7")
    config = load_health_config()
    assert (config.timeout_seconds, config.watchdog_failures) == (5.5, 7)


def test_invalid_values_use_the_defaults(monkeypatch):
    for name in ("TIMEOUT_SECONDS", "WATCHDOG_ENABLED", "WATCHDOG_FAILURES"):
        monkeypatch.setenv("HEALTH_" + name, "bad")
    config = load_health_config()
    assert (config.timeout_seconds, config.watchdog_enabled, config.watchdog_failures) == (
        90.0, False, 3)


@pytest.mark.parametrize("value,expected", [("Yes", True), ("0", False)])
def test_watchdog_switch(monkeypatch, value, expected):
    monkeypatch.setenv("HEALTH_WATCHDOG_ENABLED", value)
    assert load_health_config().watchdog_enabled is expected


@pytest.mark.parametrize("healthy,status", [(True, 200), (False, 503)])
def test_endpoint(healthy, status):
    with patch.object(health.bot, "check_health", return_value=healthy):
        assert health.health()[1] == status
