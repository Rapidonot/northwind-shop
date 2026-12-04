"""OPS-1 part 2 (decision 0029 section 13, decision 0001 amendment): gaps in the mode read.

`GET /_northwind/mode` answers the configured mode before the credential check and touches nothing.
Every other method, and every path that only looks like it, still needs the placeholder credential.
"""

from __future__ import annotations

from pathlib import Path

import httpx2 as httpx
import pytest

from northwind_llm_replay.ledger import Ledger
from northwind_llm_replay.proxy import MODE_PATH, ProxyConfig, RunningProxy, encode_test_id
from northwind_llm_replay.scripted import ScriptedLLM

pytestmark = pytest.mark.req("OPS-1")

FAKE_REAL_KEY = "nwfake-" + "twmode" * 7  # fake; built at runtime


def _untouched(
    tmp_path: Path, running: RunningProxy, upstream: ScriptedLLM, loads: list[int]
) -> None:
    assert running.proxy.state.calls == []
    assert upstream.requests == []
    assert loads == []
    ledger_file = tmp_path / "ledger.jsonl"
    assert not ledger_file.exists() or not ledger_file.read_text()
    assert not (tmp_path / "cassettes").exists()
    assert not (tmp_path / "proxy-log").exists()


def _running(tmp_path: Path, mode: str, upstream: ScriptedLLM, loads: list[int]) -> RunningProxy:
    def loader() -> str:
        loads.append(1)
        return FAKE_REAL_KEY

    ledger = Ledger(
        tmp_path / "ledger.jsonl", budget_usd=1.0, run_budget_usd=None, run_id="r", suite="t"
    )
    cfg = ProxyConfig(
        mode=mode,
        suite="t",
        cassette_root=tmp_path / "cassettes",
        ledger=ledger,
        log_path=tmp_path / "proxy-log" / "t.jsonl",
        upstream_url=upstream.url,
        key_loader=loader,
        secret_for_scan=FAKE_REAL_KEY,
    )
    return RunningProxy(cfg)


@pytest.mark.parametrize("mode", ["replay", "record", "live"])
def test_the_mode_read_needs_no_credential_even_with_a_wrong_one(tmp_path: Path, mode: str) -> None:
    loads: list[int] = []
    with ScriptedLLM(require_placeholder=False) as upstream:
        with _running(tmp_path, mode, upstream, loads) as running:
            bare = httpx.get(running.url + MODE_PATH, timeout=5)
            wrong = httpx.get(
                running.url + MODE_PATH, headers={"x-api-key": "not-the-placeholder"}, timeout=5
            )
            with_query = httpx.get(running.url + MODE_PATH + "?x=1", timeout=5)
            _untouched(tmp_path, running, upstream, loads)
    for reply in (bare, wrong, with_query):
        assert reply.status_code == 200
        assert reply.json() == {"mode": mode}


@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE", "PATCH"])
def test_other_methods_on_the_mode_path_are_not_a_mode_read(tmp_path: Path, method: str) -> None:
    loads: list[int] = []
    with ScriptedLLM(require_placeholder=False) as upstream:
        with _running(tmp_path, "live", upstream, loads) as running:
            reply = httpx.request(method, running.url + MODE_PATH, timeout=5)
            reply_tagged = httpx.request(
                method, running.url + "/_t/" + encode_test_id("t::x") + MODE_PATH, timeout=5
            )
    for r in (reply, reply_tagged):
        assert r.status_code != 200
        assert _json_or_empty(r).get("mode") is None


def test_head_on_the_mode_path_is_not_a_mode_read(tmp_path: Path) -> None:
    loads: list[int] = []
    with ScriptedLLM(require_placeholder=False) as upstream:
        with _running(tmp_path, "live", upstream, loads) as running:
            reply = httpx.head(running.url + MODE_PATH, timeout=5)
            assert reply.status_code != 200
            assert running.proxy.state.calls == [] or all(
                c.get("path") != MODE_PATH or c.get("method") != "GET"
                for c in running.proxy.state.calls
            )
            assert upstream.requests == []


@pytest.mark.parametrize(
    "path",
    [
        MODE_PATH + "/",
        MODE_PATH + "s",
        "/v1" + MODE_PATH,
        MODE_PATH.upper(),
        "/_Northwind/mode",
        "/_northwind/Mode",
        "/_northwind",
        "/_northwind/mode/extra",
    ],
)
def test_look_alike_paths_get_no_pre_credential_mode_answer(tmp_path: Path, path: str) -> None:
    loads: list[int] = []
    with ScriptedLLM(require_placeholder=False) as upstream:
        with _running(tmp_path, "live", upstream, loads) as running:
            reply = httpx.get(running.url + path, timeout=5)
    assert reply.status_code != 200 or _json_or_empty(reply) != {"mode": "live"}


def test_a_look_alike_still_needs_the_placeholder_credential(tmp_path: Path) -> None:
    """In replay mode a look-alike takes the ordinary path: no credential, no success."""
    loads: list[int] = []
    with ScriptedLLM(require_placeholder=False) as upstream:
        with _running(tmp_path, "replay", upstream, loads) as running:
            reply = httpx.get(running.url + MODE_PATH + "/", timeout=5)
            assert reply.status_code in (401, 403)
            assert upstream.requests == []
            assert loads == []


def test_a_post_without_the_placeholder_is_refused_as_before(tmp_path: Path) -> None:
    loads: list[int] = []
    with ScriptedLLM(require_placeholder=False) as upstream:
        with _running(tmp_path, "replay", upstream, loads) as running:
            reply = httpx.post(running.url + "/v1/messages", json={"model": "m"}, timeout=5)
            assert reply.status_code in (401, 403)
            assert upstream.requests == []


@pytest.mark.parametrize("mode", ["replay", "live"])
def test_the_test_prefix_route_answers_read_only(tmp_path: Path, mode: str) -> None:
    loads: list[int] = []
    with ScriptedLLM(require_placeholder=False) as upstream:
        with _running(tmp_path, mode, upstream, loads) as running:
            tagged = httpx.get(
                running.url + "/_t/" + encode_test_id("some::test[1]") + MODE_PATH, timeout=5
            )
            _untouched(tmp_path, running, upstream, loads)
    assert tagged.status_code == 200 and tagged.json() == {"mode": mode}


def test_a_scripted_server_answers_any_prefixed_get_and_records_nothing() -> None:
    with ScriptedLLM(require_placeholder=True) as llm:
        llm.reply("one")
        for path in (MODE_PATH, "/_t/abc" + MODE_PATH):
            reply = httpx.get(llm.url + path, timeout=5)
            assert reply.status_code == 200 and reply.json() == {"mode": "scripted"}
        assert llm.requests == []


def test_a_scripted_server_does_not_answer_a_post_to_the_mode_path() -> None:
    with ScriptedLLM(require_placeholder=False) as llm:
        reply = httpx.post(llm.url + MODE_PATH, json={}, timeout=5)
    assert reply.status_code != 200 or _json_or_empty(reply) != {"mode": "scripted"}


def _json_or_empty(reply: httpx.Response) -> dict[str, object]:
    try:
        body = reply.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}
