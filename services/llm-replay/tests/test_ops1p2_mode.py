"""OPS-1 part 2, the user's live look (2026-12-03): the console labels each trace by how its model
calls were served, so it asks the dev proxy once at the trace's start: `GET /_northwind/mode`.

The answer is the proxy's mode and nothing else. It is read-only: no credential, no upstream call,
no key load, no ledger entry, no log line, no cassette, and a scripted server does not spend a
canned reply on it. Any other method on that path is not a mode read.
"""

from __future__ import annotations

from pathlib import Path

import httpx2 as httpx
import pytest

from northwind_llm_replay.ledger import Ledger
from northwind_llm_replay.proxy import MODE_PATH, ProxyConfig, RunningProxy, encode_test_id
from northwind_llm_replay.scripted import ScriptedLLM

pytestmark = pytest.mark.req("OPS-1")

FAKE_REAL_KEY = "nwfake-" + "modekey" * 6  # fake; built at runtime


@pytest.mark.parametrize("mode", ["replay", "record", "live"])
def test_the_proxy_answers_its_mode_and_touches_nothing(tmp_path: Path, mode: str) -> None:
    loads: list[int] = []

    def loader() -> str:
        loads.append(1)
        return FAKE_REAL_KEY

    ledger = Ledger(
        tmp_path / "ledger.jsonl", budget_usd=1.0, run_budget_usd=None, run_id="r", suite="t"
    )
    with ScriptedLLM(require_placeholder=False) as upstream:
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
        with RunningProxy(cfg) as running:
            plain = httpx.get(running.url + MODE_PATH, timeout=5)
            tagged = httpx.get(running.url + "/_t/" + encode_test_id("t::x") + MODE_PATH, timeout=5)
            assert running.proxy.state.calls == []
            assert upstream.requests == []
            assert loads == []
            ledger_file = tmp_path / "ledger.jsonl"
            assert not ledger_file.exists() or not ledger_file.read_text()
            assert not (tmp_path / "cassettes").exists()
            assert not (tmp_path / "proxy-log").exists()
            # Not a mode read: it takes the ordinary path, and answers no mode.
            posted = httpx.post(running.url + MODE_PATH, json={}, timeout=5)
    assert plain.status_code == 200 and plain.json() == {"mode": mode}
    assert tagged.status_code == 200 and tagged.json() == {"mode": mode}
    assert posted.status_code != 200 or posted.json() != {"mode": mode}


def test_a_scripted_server_says_scripted_and_keeps_its_replies() -> None:
    with ScriptedLLM(require_placeholder=False) as llm:
        llm.reply("hello")
        reply = httpx.get(llm.url + MODE_PATH, timeout=5)
        assert reply.status_code == 200 and reply.json() == {"mode": "scripted"}
        assert llm.requests == []
        answered = httpx.post(
            llm.url + "/v1/messages",
            json={"model": "m", "max_tokens": 8, "messages": [{"role": "user", "content": "x"}]},
            timeout=5,
        )
    assert answered.status_code == 200
