"""Tests verifying Docker Compose services, localhost-only binding, and healthchecks."""

from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
COMPOSE_FILE = REPO_ROOT / "docker-compose.yaml"


def test_compose_defines_required_services_with_localhost_only_ports() -> None:
    assert COMPOSE_FILE.is_file(), "docker-compose.yaml must exist at repository root"
    data = yaml.safe_load(COMPOSE_FILE.read_text(encoding="utf-8"))
    services = data["services"]

    assert set(services.keys()) == {
        "postgres",
        "redis",
        "backend",
        "celery-worker",
        "celery-beat",
        "frontend",
    }

    for service_name, service_cfg in services.items():
        assert "healthcheck" in service_cfg, f"{service_name} must define a healthcheck"
        ports = service_cfg.get("ports", [])
        if service_name in {"postgres", "redis", "backend", "frontend"}:
            assert ports, f"{service_name} must expose its localhost port"
        for mapping in ports:
            assert isinstance(mapping, str)
            assert mapping.startswith("127.0.0.1:"), (
                f"{service_name} port mapping {mapping!r} must bind strictly to 127.0.0.1"
            )

    assert services["backend"]["environment"]["EXECUTION_MODE"] == "PAPER"
    assert services["celery-worker"]["environment"]["EXECUTION_MODE"] == "PAPER"
    assert services["celery-beat"]["environment"]["EXECUTION_MODE"] == "PAPER"
    assert services["celery-worker"]["environment"]["TZ"] == "Asia/Kolkata"
    assert services["celery-beat"]["environment"]["TZ"] == "Asia/Kolkata"
