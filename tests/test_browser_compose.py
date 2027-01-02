"""Guards how docker/docker-compose.yml wires the browser: no route of its own, one way out, one way in."""
from pathlib import Path

import yaml

COMPOSE = yaml.safe_load((Path(__file__).resolve().parents[1] / "docker" / "docker-compose.yml").read_text(encoding="utf-8"))
SERVICES = COMPOSE["services"]
NETWORKS = COMPOSE["networks"]


def _members(network):
    return {name for name, service in SERVICES.items() if network in service.get("networks", [])}


def _aliases(service, network):
    return (SERVICES[service]["networks"][network] or {}).get("aliases", [])


def _environment(service):
    return dict(entry.split("=", 1) for entry in SERVICES[service]["environment"])


def test_the_browser_is_on_the_internal_network_only():
    assert list(SERVICES["playwright_mcp"]["networks"]) == ["browser-net"]
    assert _aliases("playwright_mcp", "browser-net") == ["browser"]
    assert NETWORKS["browser-net"]["internal"] is True
    assert NETWORKS["browser-net"]["driver_opts"] == {"com.docker.network.bridge.gateway_mode_ipv4": "isolated"}
    assert _members("browser-net") == {"playwright_mcp", "browser_relay", "way_out"}
    assert "ports" not in SERVICES["playwright_mcp"] and "extra_hosts" not in SERVICES["playwright_mcp"]


def test_the_browser_is_told_the_way_out():
    assert _environment("playwright_mcp")["WAY_OUT"] == "way-out-inner:1080"


def test_the_app_reaches_the_browser_through_the_relay():
    assert set(SERVICES["browser_relay"]["networks"]) == {"secure-internal", "browser-net"}
    assert _aliases("browser_relay", "secure-internal") == ["playwright_mcp"]
    assert SERVICES["browser_relay"]["build"]["dockerfile"] == "docker/Dockerfile.relay"
    assert SERVICES["browser_relay"]["image"] != SERVICES["code_runner_mcp"]["image"]
    assert _environment("browser_relay")["RELAY_TARGETS"] == "8001=browser:8001,6080=browser:6080"


def test_the_way_out_listens_inside_and_alone_goes_out():
    way_out = SERVICES["way_out"]
    assert way_out["image"] == "my-ai-way-out" and "build" not in way_out and "volumes" not in way_out
    assert "secrets" not in way_out and "ports" not in way_out
    assert way_out["command"] == ["python", "-m", "browser.way_out"]
    assert set(way_out["networks"]) == {"browser-net", "browser-egress"}
    assert _aliases("way_out", "browser-net") == ["way-out-inner"]
    assert _environment("way_out") == {"LISTEN_HOST": "way-out-inner"}
    assert _members("browser-egress") == {"way_out"}
    assert NETWORKS["browser-egress"]["driver_opts"] == {"com.docker.network.bridge.enable_icc": "false"}


def test_both_new_services_restart_and_check_their_health():
    for name in ("browser_relay", "way_out"):
        assert SERVICES[name]["restart"] == "unless-stopped"
        assert SERVICES[name]["healthcheck"] == SERVICES["code_runner_mcp"]["healthcheck"]
