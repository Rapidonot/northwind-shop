"""OPS-1 part 2 (decision 0029 section 13): gaps in `live_trace.served`.

A small local server plays the proxy so each answer shape can be checked: only exactly "live" or
"replay" counts; everything else is "unknown", never "replay", and nothing raises. With the console
off nothing is requested at all.
"""

from __future__ import annotations

import asyncio
import socket
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, Response
from starlette.routing import Route

from northwind_common.llm import AgentRuntime
from northwind_gateway import demo_store, live_trace
from northwind_gateway.staff.flag import DEMO_STAFF_ENV
from northwind_llm_replay.scripted import ServerThread

pytestmark = pytest.mark.req("OPS-1")


class Fake:
    """A 127.0.0.1 stand-in for the proxy: records every request, answers with `respond`."""

    def __init__(self, respond: Any) -> None:
        self.seen: list[dict[str, Any]] = []
        self._respond = respond

        async def handler(request: Request) -> Response:
            self.seen.append(
                {
                    "method": request.method,
                    "path": request.url.path,
                    "headers": {k.lower(): v for k, v in request.headers.items()},
                }
            )
            return await self._respond(request)  # type: ignore[no-any-return]

        self._thread = ServerThread(
            Starlette(routes=[Route("/{rest:path}", handler, methods=["GET", "POST"])])
        )

    def __enter__(self) -> Fake:
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._thread.stop()

    @property
    def url(self) -> str:
        return self._thread.url


def _json(body: Any, status: int = 200) -> Any:
    async def respond(_: Request) -> Response:
        return JSONResponse(body, status_code=status)

    return respond


@pytest.fixture
def store_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    root = tmp_path / "store"
    monkeypatch.setenv(DEMO_STAFF_ENV, "1")
    monkeypatch.setenv(demo_store.DEMO_STORE_ENV, str(root))
    demo_store.reset()
    yield root
    demo_store.reset()


def _ask(where: Any) -> str | None:
    return asyncio.run(live_trace.served(where))


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ({"mode": "live"}, "live"),
        ({"mode": "replay"}, "replay"),
        ({"mode": "record"}, "unknown"),
        ({"mode": "scripted"}, "unknown"),
        ({"mode": "LIVE"}, "unknown"),
        ({"mode": "Replay"}, "unknown"),
        ({"mode": " live"}, "unknown"),
        ({"mode": ""}, "unknown"),
        ({"mode": None}, "unknown"),
        ({"mode": ["live"]}, "unknown"),
        ({"mode": 1}, "unknown"),
        ({}, "unknown"),
        ({"other": "live"}, "unknown"),
        (["live"], "unknown"),
        (["replay"], "unknown"),
        ("live", "unknown"),
        (None, "unknown"),
    ],
)
def test_only_exactly_live_or_replay_counts(store_on: Path, body: Any, expected: str) -> None:
    with Fake(_json(body)) as fake:
        assert _ask(fake.url) == expected


def test_extra_fields_beside_a_valid_mode(store_on: Path) -> None:
    """The contract lists extra fields among the unknown answers: the mode must be all of it."""
    with Fake(_json({"mode": "replay", "extra": 1})) as fake:
        assert _ask(fake.url) == "unknown"


@pytest.mark.parametrize("status", [201, 204, 301, 400, 401, 403, 404, 500, 503])
def test_a_non_200_answer_is_unknown_even_with_a_valid_body(store_on: Path, status: int) -> None:
    with Fake(_json({"mode": "replay"}, status)) as fake:
        assert _ask(fake.url) == "unknown"


def test_non_json_bodies_are_unknown(store_on: Path) -> None:
    async def text(_: Request) -> Response:
        return PlainTextResponse("replay")

    async def broken(_: Request) -> Response:
        return Response('{"mode": "replay"', media_type="application/json")

    async def empty(_: Request) -> Response:
        return Response("", media_type="application/json")

    for respond in (text, broken, empty):
        with Fake(respond) as fake:
            assert _ask(fake.url) == "unknown"


def test_a_slow_proxy_is_unknown_within_about_the_timeout(store_on: Path) -> None:
    async def slow(_: Request) -> Response:
        await asyncio.sleep(3)
        return JSONResponse({"mode": "replay"})

    with Fake(slow) as fake:
        started = time.monotonic()
        answer = _ask(fake.url)
        elapsed = time.monotonic() - started
    assert answer == "unknown"
    assert elapsed < 2.5


def test_connection_refused_is_unknown_not_an_error(store_on: Path) -> None:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    assert _ask(f"http://127.0.0.1:{port}") == "unknown"


@pytest.mark.parametrize("bad", ["", "not a url", "http://", "ftp://127.0.0.1:1", "http://[::1"])
def test_a_garbage_base_url_is_unknown_not_an_error(store_on: Path, bad: str) -> None:
    assert _ask(bad) == "unknown"


def test_one_get_to_the_mode_path_with_no_credential(store_on: Path) -> None:
    with Fake(_json({"mode": "live"})) as fake:
        assert _ask(fake.url) == "live"
        assert _ask(fake.url + "/") == "live"  # a trailing slash on the base is tolerated
    assert [s["method"] for s in fake.seen] == ["GET", "GET"]
    assert {s["path"] for s in fake.seen} == {live_trace.MODE_PATH}
    for seen in fake.seen:
        assert "x-api-key" not in seen["headers"]
        assert "authorization" not in seen["headers"]


def test_one_question_per_call(store_on: Path) -> None:
    with Fake(_json({"mode": "replay"})) as fake:
        _ask(fake.url)
    assert len(fake.seen) == 1


@pytest.mark.parametrize("proxy_env", ["HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"])
def test_the_environment_proxy_is_ignored(
    store_on: Path, monkeypatch: pytest.MonkeyPatch, proxy_env: str
) -> None:
    """trust_env=False: a proxy variable that points nowhere must not redirect the question."""
    monkeypatch.setenv("NO_PROXY", "")
    monkeypatch.setenv("no_proxy", "")
    monkeypatch.setenv(proxy_env, "http://127.0.0.1:9")
    with Fake(_json({"mode": "live"})) as fake:
        assert _ask(fake.url) == "live"
    assert len(fake.seen) == 1


def test_a_proxy_that_redirects_is_unknown(store_on: Path) -> None:
    async def redirect(_: Request) -> Response:
        return Response(status_code=302, headers={"location": "/elsewhere"})

    with Fake(redirect) as fake:
        assert _ask(fake.url) == "unknown"


def _runtime(tmp_path: Path, env: dict[str, str]) -> AgentRuntime:
    return AgentRuntime(
        root=tmp_path,
        config_dir=tmp_path / "c",
        workdir=tmp_path / "w",
        launcher=tmp_path / "l",
        env=env,
    )


def test_the_base_url_comes_from_a_runtimes_child_env(
    store_on: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with Fake(_json({"mode": "live"})) as fake, Fake(_json({"mode": "replay"})) as other:
        monkeypatch.setenv("LLM_PROXY_URL", other.url)
        runtime = _runtime(tmp_path, {"ANTHROPIC_BASE_URL": fake.url})
        assert _ask(runtime) == "live"
    assert len(fake.seen) == 1
    assert other.seen == []


def test_a_runtime_without_a_base_url_falls_back_to_proxy_url(
    store_on: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with Fake(_json({"mode": "replay"})) as fallback:
        monkeypatch.setenv("LLM_PROXY_URL", fallback.url)
        assert _ask(_runtime(tmp_path, {})) == "replay"
        assert _ask(_runtime(tmp_path, {"ANTHROPIC_BASE_URL": ""})) == "replay"
        assert _ask(None) == "replay"
    assert len(fallback.seen) == 3


def test_with_the_console_off_no_request_is_made_for_any_kind_of_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(DEMO_STAFF_ENV, raising=False)
    monkeypatch.delenv(demo_store.DEMO_STORE_ENV, raising=False)
    demo_store.reset()
    try:
        with Fake(_json({"mode": "live"})) as fake:
            monkeypatch.setenv("LLM_PROXY_URL", fake.url)
            assert _ask(fake.url) is None
            assert _ask(_runtime(tmp_path, {"ANTHROPIC_BASE_URL": fake.url})) is None
            assert _ask(None) is None
        assert fake.seen == []
    finally:
        demo_store.reset()


def test_with_the_console_off_a_dead_target_is_still_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(DEMO_STAFF_ENV, raising=False)
    demo_store.reset()
    try:
        assert _ask("http://127.0.0.1:9") is None
    finally:
        demo_store.reset()
