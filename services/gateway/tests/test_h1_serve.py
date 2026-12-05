"""H-1, the advisor's point 2: the hosted gateway runs as one process (one uvicorn worker), because
its limits are in memory. The entrypoint is pinned here; the compose command in test_h1_infra.py."""

from __future__ import annotations

from typing import Any

import pytest

from northwind_gateway import serve

pytestmark = pytest.mark.req("H-1")


def run_with(environ: dict[str, str]) -> tuple[int, list[dict[str, Any]]]:
    calls: list[dict[str, Any]] = []

    def fake_run(app: str, **kwargs: Any) -> None:
        calls.append({"app": app, **kwargs})

    return serve.main(environ, run=fake_run), calls


def test_always_one_worker() -> None:
    for environ in ({}, {"HOSTED": "1"}, {"HOSTED": "1", "WEB_CONCURRENCY": "1"}):
        status, calls = run_with(environ)
        assert status == 0
        assert calls == [
            {
                "app": "northwind_gateway.app:app",
                "host": "127.0.0.1",
                "port": 8000,
                "workers": 1,
                "proxy_headers": False,
            }
        ]


@pytest.mark.parametrize("value", ["2", "4", "0", "many"])
def test_hosted_refuses_another_worker_count(value: str) -> None:
    status, calls = run_with({"HOSTED": "1", "WEB_CONCURRENCY": value})
    assert status == 2
    assert calls == []


def test_unhosted_ignores_web_concurrency_but_still_runs_one_worker() -> None:
    status, calls = run_with({"WEB_CONCURRENCY": "4"})
    assert status == 0 and calls[0]["workers"] == 1


def test_host_and_port_come_from_the_environment() -> None:
    every = "0.0.0.0"  # noqa: S104 - the container's address, as compose sets it
    _, calls = run_with({"HOSTED": "1", "GATEWAY_HOST": every, "GATEWAY_PORT": "8080"})
    assert (calls[0]["host"], calls[0]["port"]) == (every, 8080)
