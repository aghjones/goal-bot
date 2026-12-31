"""
Tests for the Lightsail deploy script.
"""

from unittest.mock import MagicMock

import pytest

from scripts import deploy_lightsail
from scripts.deploy_lightsail import deploy

CONTAINER = {"image": "bot:old", "command": ["python"], "environment": {"KEY": "secret"},
             "ports": {"5000": "HTTP"}}
OLD       = {"version": 1, "state": "ACTIVE", "createdAt": 0, "containers": {"bot": CONTAINER}}


@pytest.fixture(autouse=True)
def _no_waiting(monkeypatch):
    monkeypatch.setattr(deploy_lightsail, "POLL_SECONDS", 0)


def _client(*states, current=None) -> MagicMock:
    client = MagicMock()
    client.get_container_services.side_effect = [
        {"containerServices": [state]} for state in ({"currentDeployment": current or OLD}, *states)]
    client.create_container_service_deployment.return_value = {
        "containerService": {"nextDeployment": {"version": 2}}}
    return client


def test_only_the_image_changes_and_secrets_are_not_printed(capsys):
    """
    The settings should be copied from the running deployment.
    """
    client = _client({"currentDeployment": OLD, "nextDeployment": {"version": 2}},
                     {"currentDeployment": {"version": 2}})
    deploy(client, "goal-bot", "bot:new")
    client.create_container_service_deployment.assert_called_once_with(
        serviceName="goal-bot", containers={"bot": {**CONTAINER, "image": "bot:new"}})
    assert "secret" not in capsys.readouterr().out


def test_public_endpoint_is_kept():
    """
    A service with a public address should keep it.
    """
    endpoint = {"containerName": "bot", "containerPort": 80, "healthCheck": {"path": "/health"}}
    client   = _client({"currentDeployment": {"version": 2}}, current={**OLD, "publicEndpoint": endpoint})
    deploy(client, "goal-bot", "bot:new")
    request = client.create_container_service_deployment.call_args.kwargs
    assert request["publicEndpoint"] == endpoint


def test_failed_deployment_fails_the_job():
    """
    Lightsail goes back to the previous version when a deployment fails.
    """
    with pytest.raises(SystemExit, match="failed"):
        deploy(_client({"currentDeployment": OLD}), "goal-bot", "bot:new")


def test_first_deployment_has_to_be_made_by_hand():
    """
    There are no settings to copy before the first deployment.
    """
    client = MagicMock()
    client.get_container_services.return_value = {"containerServices": [{"state": "READY"}]}
    with pytest.raises(SystemExit, match="exactly one container"):
        deploy(client, "goal-bot", "bot:new")
    client.create_container_service_deployment.assert_not_called()
