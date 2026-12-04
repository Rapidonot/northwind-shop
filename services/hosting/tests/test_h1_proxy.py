"""H-1: the hosted proxy (plan items 1-3; the advisor's points 1, 3 and 4).

Recordings first and free; live only when every check passes; resting otherwise; nothing written but
the ledger; the key never reaches a response or a log line. The upstream is a mock transport: $0.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx2 as httpx
import pytest
from starlette.testclient import TestClient

from northwind_common.llm import PLACEHOLDER_API_KEY
from northwind_hosting.config import LIVE_OFF_FLAG, HostedSettings
from northwind_hosting.ledger import HostedLedger
from northwind_hosting.proxy import BLOCKED, RESTING, STATUS_PATH, HostedProxy, create_app
from northwind_llm_replay.cassette import Cassette
from northwind_llm_replay.proxy import MODE_PATH
from northwind_llm_replay.scrub import match_key, request_hash, scrub

pytestmark = pytest.mark.req("H-1")

MODEL = "claude-sonnet-5-5"
SUITE = "assistant-smoke"
KEY = "sk-ant-api03-" + "Zq7" * 30  # a made-up key, long enough for 16-character fragments
HEADERS = {"anthropic-version": "2023-06-01", "x-api-key": PLACEHOLDER_API_KEY}
PATH = "/v1/messages"


def body(text: str, max_tokens: int = 100) -> dict[str, Any]:
    return {
        "model": MODEL,
        "max_tokens": max_tokens,
        "messages": [{"role": "user", "content": text}],
    }


def sse(text: str = "hello", usage_out: int = 20) -> str:
    events: list[dict[str, Any]] = [
        {"type": "message_start", "message": {"usage": {"input_tokens": 50, "output_tokens": 1}}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": text}},
        {
            "type": "message_delta",
            "delta": {"stop_reason": "end_turn"},
            "usage": {"output_tokens": usage_out},
        },
        {"type": "message_stop"},
    ]
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)


class Upstream:
    def __init__(self) -> None:
        self.calls: list[httpx.Request] = []
        self.reply: Callable[[httpx.Request], httpx.Response] = lambda _r: httpx.Response(
            200, text=sse(), headers={"content-type": "text/event-stream"}
        )

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        return self.reply(request)


class Rig:
    def __init__(self, tmp: Path, *, live: bool = True, ledger: bool = True) -> None:
        self.root = tmp / "cassettes"
        (self.root / SUITE).mkdir(parents=True)
        self.store = tmp / "store"
        self.store.mkdir()
        self.ledger_path = tmp / "ledger" / "ledger.jsonl"
        self.ledger_path.parent.mkdir()
        if ledger:
            self.ledger_path.touch()
        self.settings = HostedSettings(
            ledger_path=self.ledger_path,
            store_dir=self.store,
            cassette_root=self.root,
            suites=(SUITE,),
            daily_cap_usd=5.0,
            total_cap_usd=20.0,
            live_at_start=live,
            port=0,
        )
        self.upstream = Upstream()
        self.key: str | None = KEY
        self.proxy = HostedProxy(
            self.settings,
            HostedLedger(self.ledger_path, daily_cap_usd=5.0, total_cap_usd=20.0),
            key=lambda: self.key,
            upstream_url="https://upstream.invalid",
            transport=httpx.MockTransport(self.upstream),
        )
        self.client = TestClient(create_app(self.proxy))

    def record(self, request_body: dict[str, Any], answer: str) -> str:
        key = match_key("POST", PATH, HEADERS, scrub(request_body))
        h = request_hash(key)
        cassette = Cassette(
            hash=h,
            suite=SUITE,
            recorded_at="2026-12-01T00:00:00+00:00",
            match=key,
            status=200,
            content_type="text/event-stream",
            kind="sse",
            body=answer,
            model=MODEL,
            usage={"input_tokens": 1, "output_tokens": 1},
            cost_usd=0.0,
            test_id=None,
            seq=None,
        )
        (self.root / SUITE / f"{h}.json").write_text(cassette.to_json())
        return h

    def post(self, request_body: dict[str, Any]) -> httpx.Response:
        return self.client.post(PATH, json=request_body, headers=HEADERS)

    def ledger_lines(self) -> list[dict[str, Any]]:
        if not self.ledger_path.exists():
            return []
        return [json.loads(x) for x in self.ledger_path.read_text().splitlines() if x.strip()]

    def files(self) -> set[Path]:
        return {p for p in self.root.parent.rglob("*") if p.is_file()}


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[Rig]:
    yield Rig(tmp_path)


def is_resting(response: httpx.Response) -> bool:
    data = response.json()
    return (
        response.status_code == 400 and data["message"] == RESTING and data["isRetryable"] is False
    )


# -- recordings first --


def test_a_recorded_request_is_served_free_with_live_off(tmp_path: Path) -> None:
    rig = Rig(tmp_path, live=False)
    rig.record(body("recorded"), sse("from the cassette"))
    response = rig.post(body("recorded"))
    assert response.status_code == 200
    assert "from the cassette" in response.text
    assert rig.upstream.calls == []
    assert rig.ledger_lines() == []


def test_a_recorded_request_is_served_free_with_live_on(rig: Rig) -> None:
    rig.record(body("recorded"), sse("from the cassette"))
    assert "from the cassette" in rig.post(body("recorded")).text
    assert rig.upstream.calls == []
    assert rig.ledger_lines() == []


# -- live, and when it is off --


def test_a_miss_goes_live_and_is_settled_at_its_real_cost(rig: Rig) -> None:
    response = rig.post(body("new question"))
    assert response.status_code == 200 and "hello" in response.text
    assert len(rig.upstream.calls) == 1
    sent = rig.upstream.calls[0]
    assert sent.headers["x-api-key"] == KEY
    kinds = [line["type"] for line in rig.ledger_lines()]
    assert kinds == ["reserve", "settle"]
    reserve, settle = rig.ledger_lines()
    assert 0 < settle["cost_usd"] < reserve["amount_usd"]


def test_live_is_off_unless_hosted_live_was_1_at_start(tmp_path: Path) -> None:
    rig = Rig(tmp_path, live=False)
    assert is_resting(rig.post(body("new question")))
    assert rig.upstream.calls == []
    assert rig.client.get(STATUS_PATH).json() == {"live": False}


def test_the_flag_file_stops_live_at_once_and_removing_it_resumes(rig: Rig) -> None:
    assert rig.client.get(STATUS_PATH).json() == {"live": True}
    (rig.store / LIVE_OFF_FLAG).touch()
    assert is_resting(rig.post(body("q1")))
    assert rig.client.get(STATUS_PATH).json() == {"live": False}
    (rig.store / LIVE_OFF_FLAG).unlink()
    assert rig.post(body("q2")).status_code == 200
    assert len(rig.upstream.calls) == 1


def test_a_flag_check_that_errors_means_live_is_off(rig: Rig) -> None:
    """Fail-first (the advisor's point 3): the store directory is gone (a check that fails, not a
    missing flag). Mutant: treat any OSError as "no flag"."""
    rig.store.rmdir()
    assert is_resting(rig.post(body("q")))
    assert rig.upstream.calls == []


def test_a_flag_check_that_errors_on_a_file_in_place_of_the_directory_is_off(rig: Rig) -> None:
    rig.store.rmdir()
    rig.store.write_text("not a directory")
    assert is_resting(rig.post(body("q")))
    assert rig.upstream.calls == []


def test_a_missing_ledger_at_start_means_no_live_call(tmp_path: Path) -> None:
    """Fail-first (the advisor's point 1): no ledger, no live call, and no ledger is created."""
    rig = Rig(tmp_path, ledger=False)
    assert is_resting(rig.post(body("q")))
    assert rig.upstream.calls == []
    assert not rig.ledger_path.exists()
    assert rig.client.get(STATUS_PATH).json() == {"live": False}


def test_a_ledger_removed_while_running_means_no_live_call(rig: Rig) -> None:
    assert rig.post(body("q1")).status_code == 200
    rig.ledger_path.unlink()
    assert is_resting(rig.post(body("q2")))
    assert len(rig.upstream.calls) == 1
    assert not rig.ledger_path.exists()


def test_no_key_means_no_live_call(rig: Rig) -> None:
    rig.key = None
    assert is_resting(rig.post(body("q")))
    assert rig.upstream.calls == []


def test_a_cap_reached_is_resting_and_nothing_is_sent(rig: Rig) -> None:
    rig.ledger_path.write_text(
        json.dumps(
            {
                "type": "reserve",
                "id": "x",
                "ts": "2026-12-04T00:00:00+00:00",
                "model": MODEL,
                "amount_usd": 19.99,
            }
        )
        + "\n"
    )
    assert is_resting(rig.post(body("q", max_tokens=8000)))  # within the runner gate's ceiling
    assert rig.upstream.calls == []


def test_the_mode_answer_is_replay_only_when_nothing_can_go_live(tmp_path: Path) -> None:
    assert Rig(tmp_path / "a", live=False).client.get(MODE_PATH).json() == {"mode": "replay"}
    assert Rig(tmp_path / "b").client.get(MODE_PATH).json() == {"mode": "hosted"}


def test_refuses_any_credential_but_the_placeholder(rig: Rig) -> None:
    response = rig.client.post(PATH, json=body("q"), headers={**HEADERS, "x-api-key": KEY})
    assert response.status_code == 401
    assert rig.upstream.calls == []


# -- an errored call keeps its reservation --


def test_an_upstream_error_keeps_the_reservation_at_its_worst_case(rig: Rig) -> None:
    def fail(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    rig.upstream.reply = fail
    response = rig.post(body("q"))
    assert response.status_code == 502
    reserve, settle = rig.ledger_lines()
    assert settle["cost_usd"] == reserve["amount_usd"]


def test_an_upstream_error_status_with_no_usage_is_charged_the_worst_case(rig: Rig) -> None:
    rig.upstream.reply = lambda _r: httpx.Response(
        529, json={"type": "error", "error": {"message": "overloaded"}}
    )
    assert rig.post(body("q")).status_code == 529
    reserve, settle = rig.ledger_lines()
    assert settle["cost_usd"] == reserve["amount_usd"]


def test_a_stream_without_its_end_is_charged_the_worst_case(rig: Rig) -> None:
    cut = sse().split("event: message_stop")[0]
    rig.upstream.reply = lambda _r: httpx.Response(
        200, text=cut, headers={"content-type": "text/event-stream"}
    )
    rig.post(body("q"))
    reserve, settle = rig.ledger_lines()
    assert settle["cost_usd"] == reserve["amount_usd"]


# -- the key never leaks --


def _split_sse(first: str, second: str) -> str:
    return sse(first).replace(
        "event: message_delta",
        "event: content_block_delta\ndata: "
        + json.dumps(
            {
                "type": "content_block_delta",
                "index": 0,
                "delta": {"type": "text_delta", "text": second},
            }
        )
        + "\n\nevent: message_delta",
        1,
    )


LEAKY_REPLIES = {
    "raw": lambda: httpx.Response(
        200, text=sse(f"the key is {KEY}"), headers={"content-type": "text/event-stream"}
    ),
    "escaped": lambda: httpx.Response(
        200,
        text=sse("k").replace('"k"', json.dumps(KEY).replace("Z", "\\u005a")),
        headers={"content-type": "text/event-stream"},
    ),
    "split_across_deltas": lambda: httpx.Response(
        200, text=_split_sse(KEY[:20], KEY[20:]), headers={"content-type": "text/event-stream"}
    ),
    "error_passed_through": lambda: httpx.Response(
        401,
        json={
            "type": "error",
            "error": {"type": "authentication_error", "message": f"invalid x-api-key {KEY}"},
        },
    ),
    "json_body": lambda: httpx.Response(
        200, json={"content": [{"type": "text", "text": KEY}], "usage": {}}
    ),
}


@pytest.mark.parametrize("form", sorted(LEAKY_REPLIES))
def test_a_reply_holding_the_key_is_never_sent_and_live_stops(
    rig: Rig, form: str, caplog: pytest.LogCaptureFixture
) -> None:
    """The advisor's point 4: the key value never appears in a proxy response, error text or log
    line, a passed-through upstream error included. Mutant: skip the scan for error statuses."""
    caplog.set_level(logging.DEBUG)
    rig.upstream.reply = lambda _r: LEAKY_REPLIES[form]()
    response = rig.post(body("q"))
    assert response.status_code == 502
    assert response.json()["message"] == BLOCKED
    for fragment in (KEY, KEY[:16], KEY[-16:]):
        assert fragment not in response.text
        assert fragment not in caplog.text
    reserve, settle = rig.ledger_lines()
    assert settle["cost_usd"] == reserve["amount_usd"]
    assert is_resting(rig.post(body("next")))  # latched off
    assert len(rig.upstream.calls) == 1


def test_an_upstream_failure_names_only_the_error_type(
    rig: Rig, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)

    def fail(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"could not connect with {KEY}")

    rig.upstream.reply = fail
    response = rig.post(body("q"))
    assert KEY[:16] not in response.text
    assert KEY[:16] not in caplog.text
    assert response.json()["message"] == "upstream request failed: ConnectError"


def test_log_lines_hold_no_request_text(rig: Rig, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    rig.post(body("my secret question about jackets"))
    rig.key = None
    rig.post(body("another private question"))
    assert "jackets" not in caplog.text and "private" not in caplog.text
    assert "hosted call: live" in caplog.text


# -- nothing is written but the ledger --


def test_nothing_is_written_but_the_ledger(rig: Rig) -> None:
    """No cassette, no request log, no miss diff (plan item 1)."""
    rig.record(body("recorded"), sse("r"))
    before = rig.files()
    rig.post(body("recorded"))
    rig.post(body("live miss"))
    rig.key = None
    rig.post(body("resting miss"))
    assert rig.files() - before == set()
    assert rig.files() == before
    assert len(rig.ledger_lines()) == 2


def test_no_list_of_calls_or_misses_is_kept(rig: Rig) -> None:
    for n in range(5):
        rig.post(body(f"q{n}"))
    rig.key = None
    rig.post(body("miss"))
    kept = [name for name, value in vars(rig.proxy).items() if isinstance(value, list | dict)]
    assert kept == ["_stores"]
    assert len(rig.proxy._stores) == 1


# -- security review fixes: the runner gate's request checks (M1), the leak scan (L1), errors (L4)


@pytest.mark.parametrize(
    ("change", "outcome"),
    [
        (lambda b: b.update(tools=[{"type": "web_search_20250305", "name": "web_search"}]), "tool"),
        (lambda b: b.update(model="claude-opus-5-5"), "model"),
        (lambda b: b.update(max_tokens=8193), "max-tokens"),
        (lambda b: b.update(max_tokens=True), "max-tokens"),
        (lambda b: b.update(unexpected_field=1), "field"),
        (
            lambda b: b.update(messages=[{"role": "user", "content": [{"type": "image"}]}]),
            "content",
        ),
    ],
)
def test_a_request_the_runner_would_refuse_never_goes_live(
    rig: Rig, change: Callable[[dict[str, Any]], None], outcome: str
) -> None:
    request_body = body("a miss")
    change(request_body)
    response = rig.post(request_body)
    assert response.status_code == 400
    assert response.json()["isError"] is True
    assert not is_resting(response)
    assert rig.upstream.calls == []
    assert rig.ledger_lines() == []  # nothing reserved


def test_a_beta_the_runner_would_refuse_never_goes_live(rig: Rig) -> None:
    response = rig.client.post(
        PATH, json=body("a miss"), headers={**HEADERS, "anthropic-beta": "not-a-known-beta"}
    )
    assert response.status_code == 400
    assert rig.upstream.calls == []
    assert rig.ledger_lines() == []


def test_a_query_the_runner_would_refuse_never_goes_live(rig: Rig) -> None:
    response = rig.client.post(PATH + "?beta=false", json=body("a miss"), headers=HEADERS)
    assert response.status_code == 400
    assert rig.upstream.calls == []


def test_a_body_with_duplicate_keys_never_goes_live(rig: Rig) -> None:
    raw = b'{"model": "claude-sonnet-5-5", "max_tokens": 10, "max_tokens": 9000, "messages": []}'
    response = rig.client.post(
        PATH, content=raw, headers={**HEADERS, "content-type": "application/json"}
    )
    assert response.status_code == 400
    assert rig.upstream.calls == []


def test_an_ordinary_request_still_goes_live(rig: Rig) -> None:
    assert rig.post(body("a miss", max_tokens=8192)).status_code == 200
    assert len(rig.upstream.calls) == 1


def test_the_public_key_prefix_alone_is_no_leak(rig: Rig) -> None:
    # 16 characters: the public prefix and three secret ones. The runner scans the secret part only.
    prefix_piece = KEY[:16]
    rig.upstream.reply = lambda _r: httpx.Response(
        200, text=sse(prefix_piece), headers={"content-type": "text/event-stream"}
    )
    assert rig.post(body("a miss")).status_code == 200
    assert not (rig.store / LIVE_OFF_FLAG).exists()
    assert rig.proxy.live_now()


def test_a_leak_sets_the_off_flag_so_a_restart_stays_off(rig: Rig) -> None:
    secret_piece = KEY[13:40]
    rig.upstream.reply = lambda _r: httpx.Response(
        200, text=sse(secret_piece), headers={"content-type": "text/event-stream"}
    )
    response = rig.post(body("a miss"))
    assert response.status_code == 502
    assert response.json()["message"] == BLOCKED
    assert (rig.store / LIVE_OFF_FLAG).exists()
    restarted = HostedProxy(
        rig.settings,
        HostedLedger(rig.ledger_path, daily_cap_usd=5.0, total_cap_usd=20.0),
        key=lambda: KEY,
        transport=httpx.MockTransport(rig.upstream),
    )
    assert restarted.live_now() is False


def test_any_upstream_failure_keeps_the_worst_case_and_answers_the_envelope(rig: Rig) -> None:
    def boom(_request: httpx.Request) -> httpx.Response:
        raise UnicodeEncodeError("ascii", "x", 0, 1, "not an httpx error")

    rig.upstream.reply = boom
    response = rig.post(body("a miss"))
    assert response.status_code == 502
    data = response.json()
    assert data["isError"] is True and data["errorCategory"] == "transient"
    assert KEY not in response.text
    reserve, settle = rig.ledger_lines()
    assert settle["cost_usd"] == reserve["amount_usd"]


def test_a_ledger_write_that_fails_rests_and_never_calls_upstream(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    import os

    def no_space(_fd: int) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(os, "fsync", no_space)  # the ledger's fsync
    assert is_resting(rig.post(body("a miss")))
    assert rig.upstream.calls == []


# -- the scoped re-review (2026-12-04-H-1-security-rereview.md) --


@pytest.mark.parametrize("prefix", ["/_t/some-test", "/_t/b64.c29tZS10ZXN0", "/_t/"])
def test_a_test_prefix_never_goes_live(rig: Rig, prefix: str) -> None:
    """N9: the runner refuses any `/_t/` prefix; the hosted proxy refuses it live too."""
    response = rig.client.post(prefix + PATH, json=body("a miss"), headers=HEADERS)
    assert response.status_code == 400
    data = response.json()
    assert data["message"] == "the hosted proxy refused this request"
    assert data["message"] != RESTING
    assert rig.upstream.calls == []
    assert rig.ledger_lines() == []


def test_the_off_flag_and_its_directory_entry_are_synced(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """N10: the flag reaches the disk, and so does the store directory's entry for it."""
    import os
    import stat as stat_module

    from northwind_hosting.proxy import raise_flag

    synced: list[str] = []
    real_fsync = os.fsync

    def spy(fd: int) -> None:
        synced.append("dir" if stat_module.S_ISDIR(os.fstat(fd).st_mode) else "file")
        real_fsync(fd)

    monkeypatch.setattr(os, "fsync", spy)
    assert raise_flag(rig.settings) is True
    assert (rig.store / LIVE_OFF_FLAG).exists()
    assert synced == ["file", "dir"]


def test_an_off_flag_that_cannot_be_synced_is_reported_as_not_written(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """N10: a failed fsync is `blocked-key-noflag`, never a flag taken as safe on disk."""
    import os

    from northwind_hosting.proxy import raise_flag

    def no_space(_fd: int) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(os, "fsync", no_space)
    assert raise_flag(rig.settings) is False


def test_a_leak_latches_live_off_even_when_the_flag_cannot_be_written(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The in-memory latch on its own (`blocked-key-noflag`): with no flag on disk, live still stops
    for this process, and the next miss rests without an upstream call."""
    import northwind_hosting.proxy as proxy_module

    monkeypatch.setattr(proxy_module, "raise_flag", lambda _settings: False)
    secret_piece = KEY[13:40]
    rig.upstream.reply = lambda _r: httpx.Response(
        200, text=sse(secret_piece), headers={"content-type": "text/event-stream"}
    )
    assert rig.post(body("a miss")).json()["message"] == BLOCKED
    assert not (rig.store / LIVE_OFF_FLAG).exists()
    assert rig.proxy.live_now() is False
    assert is_resting(rig.post(body("another miss")))
    assert len(rig.upstream.calls) == 1
