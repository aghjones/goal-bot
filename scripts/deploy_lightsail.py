"""
Deploy an image to a Lightsail container service that already has a deployment.

Everything except the image is copied from the running deployment, so the settings, including the
keys for posting, are only kept in Lightsail. Never print a deployment, because it contains them.

Usage: python scripts/deploy_lightsail.py <service> <image>
"""

import sys
import time
from typing import Any, Dict

WAIT_SECONDS    = 15 * 60
POLL_SECONDS    = 10
COPIED_FIELDS   = ("command", "environment", "ports")
ENDPOINT_FIELDS = ("containerName", "containerPort", "healthCheck")


def new_deployment(service : Dict[str, Any], image : str) -> Dict[str, Any]:
    """
    Return the running deployment's settings with a different image.
    """
    current = service.get("currentDeployment")
    if not current or len(current["containers"]) != 1:
        raise SystemExit("Expected the service to have a deployment with exactly one container.")
    name, container = next(iter(current["containers"].items()))
    settings = {field: container[field] for field in COPIED_FIELDS if container.get(field)}
    request  = {"containers": {name: {**settings, "image": image}}}
    if current.get("publicEndpoint"):
        request["publicEndpoint"] = {field: current["publicEndpoint"][field]
                                     for field in ENDPOINT_FIELDS
                                     if field in current["publicEndpoint"]}
    return request


def deploy(client : Any, name : str, image : str) -> None:
    """
    Deploy the image and wait until it is running.
    """
    service = client.get_container_services(serviceName=name)["containerServices"][0]
    started = client.create_container_service_deployment(
        serviceName=name, **new_deployment(service, image))["containerService"]
    version = started["nextDeployment"]["version"]
    print("Deploying version", version)

    deadline = time.monotonic() + WAIT_SECONDS
    while time.monotonic() < deadline:
        time.sleep(POLL_SECONDS)
        service = client.get_container_services(serviceName=name)["containerServices"][0]
        if (service.get("currentDeployment") or {}).get("version") == version:
            print("Version", version, "is running")
            return
        if (service.get("nextDeployment") or {}).get("version") != version:
            raise SystemExit("The deployment failed, so the previous version is still running. "
                             "See the container's log in the Lightsail console.")
    raise SystemExit("The deployment did not finish in time. Check it in the Lightsail console.")


if __name__ == "__main__":
    import boto3 # Only installed by the deploy job
    deploy(boto3.client("lightsail"), sys.argv[1], sys.argv[2])
