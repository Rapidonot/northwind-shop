"""H-1: pins on the hosted deployment files (infra/hosting/, the root .dockerignore).

Docker is terminal-only here, so these read the files: one gateway process, no published port, the
hosted key given to the hosted proxy alone, the state on named volumes, live off unless set, no
platform pin (the images build on the server for arm64 or x86_64), and nothing secret in an image.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml  # type: ignore[import-untyped]  # PyYAML, through huggingface-hub; no stubs

from northwind_hosting.config import DEFAULT_DAILY_CAP_USD, DEFAULT_TOTAL_CAP_USD, KEY_ENV

pytestmark = pytest.mark.req("H-1")

ROOT = Path(__file__).resolve().parents[3]
HOSTING = ROOT / "infra" / "hosting"
COMPOSE_PATH = HOSTING / "compose.hosted.yml"
KEY_FILE = "/etc/northwind/hosted-key.env"


@pytest.fixture(scope="module")
def compose() -> dict[str, Any]:
    loaded = yaml.safe_load(COMPOSE_PATH.read_text())
    assert isinstance(loaded, dict)
    return loaded


def services(compose: dict[str, Any]) -> dict[str, dict[str, Any]]:
    found = compose["services"]
    assert isinstance(found, dict)
    return found


def env_of(service: dict[str, Any]) -> dict[str, str]:
    environment = service.get("environment", {})
    assert isinstance(environment, dict)
    return {str(k): str(v) for k, v in environment.items()}


def test_the_expected_services(compose: dict[str, Any]) -> None:
    assert set(services(compose)) == {"db", "hosted-proxy", "app", "web", "cloudflared"}


def test_no_service_publishes_a_port(compose: dict[str, Any]) -> None:
    for name, service in services(compose).items():
        assert "ports" not in service, name
        assert service.get("network_mode") != "host", name


def test_every_service_restarts_unless_stopped(compose: dict[str, Any]) -> None:
    for name, service in services(compose).items():
        assert service.get("restart") == "unless-stopped", name


def test_no_platform_is_pinned(compose: dict[str, Any]) -> None:
    for name, service in services(compose).items():
        assert "platform" not in service, name
        assert "platforms" not in service.get("build", {}), name
    for path in (COMPOSE_PATH, HOSTING / "Dockerfile", HOSTING / "Dockerfile.web"):
        text = path.read_text()
        assert "--platform" not in text, path
        assert re.search(r"linux/(arm64|amd64|aarch64|x86_64)", text) is None, path


def test_the_hosted_key_file_is_given_to_the_hosted_proxy_alone(compose: dict[str, Any]) -> None:
    for name, service in services(compose).items():
        files = service.get("env_file", [])
        files = [files] if isinstance(files, str) else files
        if name == "hosted-proxy":
            assert files == [KEY_FILE]
        else:
            assert KEY_FILE not in files, name
        assert KEY_ENV not in env_of(service), name


def test_the_key_is_never_written_into_the_compose_file() -> None:
    text = COMPOSE_PATH.read_text()
    assert re.search(r"sk-ant-", text) is None
    assert f"{KEY_ENV}:" not in text and f"{KEY_ENV}=" not in text


def test_the_gateway_runs_as_one_process(compose: dict[str, Any]) -> None:
    app = services(compose)["app"]
    assert app["command"] == ["python", "-m", "northwind_hosting.stack"]
    assert env_of(app)["WEB_CONCURRENCY"] == "1"
    assert "deploy" not in app  # no replicas
    assert "scale" not in app


def test_the_app_is_hosted_and_reaches_the_hosted_proxy(compose: dict[str, Any]) -> None:
    env = env_of(services(compose)["app"])
    assert env["HOSTED"] == "1"
    assert env["LLM_PROXY_URL"] == "http://hosted-proxy:8790"
    assert env["GATEWAY_PORT"] == "8000"
    assert env["PORTAL_ALLOWED_HOSTS"].startswith("${NORTHWIND_DOMAIN:?")
    assert env["DEMO_STORE_DIR"] == "/var/lib/northwind/demo-store"
    assert "LLM_MODE" not in env  # the recorded requests' own mode: they must hash-match


def test_nothing_records(compose: dict[str, Any]) -> None:
    for name, service in services(compose).items():
        assert env_of(service).get("LLM_MODE") != "record", name


def test_the_hosted_proxy_is_hosted_and_live_is_off_unless_set(compose: dict[str, Any]) -> None:
    proxy = services(compose)["hosted-proxy"]
    env = env_of(proxy)
    assert proxy["command"] == ["python", "-m", "northwind_hosting"]
    assert env["HOSTED"] == "1"
    assert env["HOSTED_LIVE"] == "${HOSTED_LIVE:-0}"
    assert env["HOSTED_PROXY_PORT"] == "8790"
    assert env["HOSTED_DAILY_CAP_USD"] == f"${{HOSTED_DAILY_CAP_USD:-{DEFAULT_DAILY_CAP_USD:g}}}"
    assert env["HOSTED_TOTAL_CAP_USD"] == f"${{HOSTED_TOTAL_CAP_USD:-{DEFAULT_TOTAL_CAP_USD:g}}}"


def test_the_staff_console_has_a_settings_file_off_switch(compose: dict[str, Any]) -> None:
    """L9, the user's decision (2026-12-05): the console stays public with its notice, and
    `DEMO_STAFF_DASHBOARD=0` in the settings file turns it off at the next `app` restart."""
    env = env_of(services(compose)["app"])
    assert env["DEMO_STAFF_DASHBOARD"] == "${DEMO_STAFF_DASHBOARD:-1}"
    assert env["DEMO_STORE_DIR"] == "/var/lib/northwind/demo-store"


def _mounts(service: dict[str, Any]) -> dict[str, str]:
    out: dict[str, str] = {}
    for volume in service.get("volumes", []):
        source, target = str(volume).split(":")[:2]
        out[source] = target
    return out


def test_the_ledger_and_the_flag_live_on_a_named_volume(compose: dict[str, Any]) -> None:
    proxy = services(compose)["hosted-proxy"]
    env = env_of(proxy)
    target = _mounts(proxy)["hosted-state"]
    assert Path(env["HOSTED_LEDGER_PATH"]).parent == Path(target)
    assert env["HOSTED_STORE_DIR"] == target
    assert "hosted-state" in compose["volumes"]


def test_the_demo_store_lives_on_a_named_volume(compose: dict[str, Any]) -> None:
    app = services(compose)["app"]
    assert _mounts(app)["demo-store"] == env_of(app)["DEMO_STORE_DIR"]
    assert "demo-store" in compose["volumes"]
    assert "db-data" in compose["volumes"]


def test_the_app_never_mounts_the_ledger(compose: dict[str, Any]) -> None:
    assert "hosted-state" not in _mounts(services(compose)["app"])
    assert "hosted-state" not in _mounts(services(compose)["web"])


def test_the_python_image_runs_unprivileged_and_copies_only_the_context() -> None:
    lines = [ln.strip() for ln in (HOSTING / "Dockerfile").read_text().splitlines()]
    assert "USER app" in lines
    assert any("useradd --uid 10001" in ln for ln in lines)
    assert "&& chown -R app:app /var/lib/northwind" in lines
    assert [ln for ln in lines if ln.startswith(("COPY", "ADD"))] == [
        "COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /usr/local/bin/uv",
        "COPY . /app",
    ]
    assert not any(
        ln.startswith(("ARG", "ENV")) and re.search(r"(?i)key|secret|token", ln) for ln in lines
    )


def test_the_web_image_copies_only_the_portal_and_caddy() -> None:
    lines = [ln.strip() for ln in (HOSTING / "Dockerfile.web").read_text().splitlines()]
    assert [ln for ln in lines if ln.startswith(("COPY", "ADD"))] == [
        "COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./",
        "COPY apps/portal/package.json apps/portal/",
        "COPY apps/portal apps/portal",
        "COPY infra/hosting/Caddyfile /etc/caddy/Caddyfile",
        "COPY --from=build /src/apps/portal/dist /srv",
    ]


DOCKERIGNORE_MUST = (
    ".git",
    ".env",
    ".env.*",
    "**/.env",
    "**/.env.*",
    "**/*.env",
    "**/secrets",
    ".llm-proxy-log",
    ".claude",
)


def test_the_dockerignore_keeps_secrets_and_git_out() -> None:
    lines = {ln.strip() for ln in (ROOT / ".dockerignore").read_text().splitlines()}
    for pattern in DOCKERIGNORE_MUST:
        assert pattern in lines, pattern


def test_the_dockerignore_keeps_what_the_images_need() -> None:
    lines = [ln.strip() for ln in (ROOT / ".dockerignore").read_text().splitlines()]
    patterns = [ln for ln in lines if ln and not ln.startswith("#")]
    needed = (
        "services",
        "data",
        "evals",
        "apps",
        "apps/portal",
        "cassettes",
        "infra",
        "uv.lock",
        "pyproject.toml",
    )
    for path in needed:
        assert path not in patterns, path
        assert f"{path}/" not in patterns and f"/{path}" not in patterns, path


def test_caddy_streams_api_and_allows_turnstile_only() -> None:
    text = (HOSTING / "Caddyfile").read_text()
    assert "admin off" in text
    api = text.split("handle /api/* {", 1)[1].split("\n\t}\n", 1)[0]
    assert re.search(r"reverse_proxy app:8000 \{\s*flush_interval -1\s*\}", api)
    # Security review L6: a body limit on every /api request.
    assert re.search(r"request_body \{\s*max_size 64KB\s*\}", api)
    assert "frame-src https://challenges.cloudflare.com;" in text
    assert "script-src 'self' https://challenges.cloudflare.com;" in text
    assert "frame-ancestors 'none'" in text


def test_the_reset_restarts_the_app_only_at_four_utc() -> None:
    timer = (HOSTING / "northwind-reset.timer").read_text()
    service = (HOSTING / "northwind-reset.service").read_text()
    assert "OnCalendar=*-*-* 04:00:00 UTC" in timer
    (exec_line,) = [ln for ln in service.splitlines() if ln.startswith("ExecStart=")]
    assert exec_line.endswith(" restart app")
    assert "compose.hosted.yml" in exec_line
    assert " down" not in exec_line and " rm" not in exec_line and "volume" not in exec_line


# -- networks and limits (security review M1, L6) ------------------------------------------------

PAIRS = {"edge", "front", "llm", "data"}
EGRESS = {"tunnel-out", "app-out", "proxy-out"}
NETWORKS_OF = {
    "cloudflared": {"edge", "tunnel-out"},
    "web": {"edge", "front"},
    "app": {"front", "llm", "data", "app-out"},
    "hosted-proxy": {"llm", "proxy-out"},
    "db": {"data"},
}


def test_every_service_is_on_exactly_its_networks(compose: dict[str, Any]) -> None:
    for name, service in services(compose).items():
        assert set(service.get("networks", [])) == NETWORKS_OF[name], name


def test_the_pair_networks_are_internal_and_each_egress_has_one_service(
    compose: dict[str, Any],
) -> None:
    networks = compose["networks"]
    assert set(networks) == PAIRS | EGRESS
    for name in PAIRS:
        assert networks[name] == {"internal": True}, name
    for name in EGRESS:
        assert not (networks[name] or {}).get("internal"), name
        users = [s for s, nets in NETWORKS_OF.items() if name in nets]
        assert len(users) == 1, name


def test_only_the_app_reaches_the_hosted_proxy_and_the_database(compose: dict[str, Any]) -> None:
    def peers(target: str) -> set[str]:
        mine = set(services(compose)[target].get("networks", []))
        return {
            name
            for name, service in services(compose).items()
            if name != target and mine & set(service.get("networks", []))
        }

    assert peers("hosted-proxy") == {"app"}
    assert peers("db") == {"app"}
    assert peers("app") == {"web", "hosted-proxy", "db"}
    assert peers("cloudflared") == {"web"}


def test_every_service_has_memory_and_process_limits(compose: dict[str, Any]) -> None:
    for name, service in services(compose).items():
        assert service.get("mem_limit"), name
        assert isinstance(service.get("pids_limit"), int), name
