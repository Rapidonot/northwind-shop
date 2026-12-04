"""H-1, independent pass (test-writer): ledger, config, proxy and stack criteria that the first
tests leave thin. Written from the criteria and the module docstrings. $0: a mock upstream."""

from __future__ import annotations

import json
import logging
import multiprocessing
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx2 as httpx
import pytest
from starlette.testclient import TestClient

from northwind_common.llm import PLACEHOLDER_API_KEY
from northwind_hosting import stack
from northwind_hosting.config import (
    KEY_ENV,
    LIVE_OFF_FLAG,
    HostedSettings,
    StartupRefused,
    settings_from,
)
from northwind_hosting.ledger import CapReached, HostedLedger, LedgerUnavailable
from northwind_hosting.proxy import RESTING, HostedProxy, create_app
from northwind_llm_replay.cassette import Cassette
from northwind_llm_replay.pricing import worst_case_usd
from northwind_llm_replay.scrub import match_key, request_hash, scrub

pytestmark = pytest.mark.req("H-1")

MODEL = "claude-sonnet-5-5"
NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
FAKE_KEY = "sk-ant-api03-" + "Tw9" * 30  # an obvious placeholder, not a credential
HEADERS = {"anthropic-version": "2023-06-01", "x-api-key": PLACEHOLDER_API_KEY}


def ledger_at(
    path: Path, *, daily: float = 5.0, total: float = 20.0, now: datetime = NOW
) -> HostedLedger:
    return HostedLedger(path, daily_cap_usd=daily, total_cap_usd=total, clock=lambda: now)


@pytest.fixture
def path(tmp_path: Path) -> Path:
    p = tmp_path / "ledger.jsonl"
    p.touch()
    return p


# -- ledger: parallel callers across processes ---------------------------------------------------


def _worker(args: tuple[str, int]) -> bool:
    ledger_path, _n = args
    ledger = HostedLedger(
        Path(ledger_path),
        daily_cap_usd=0.5,
        total_cap_usd=100.0,
        clock=lambda: NOW,
    )
    try:
        ledger.reserve(model=MODEL, worst_case_usd=0.1)
    except CapReached:
        return False
    return True


def test_parallel_processes_at_the_cap_never_cross_it(path: Path) -> None:
    """Separate processes share nothing but the file: exactly 5 of 24 callers fit in $0.50."""
    ctx = multiprocessing.get_context("spawn")
    with ctx.Pool(6) as pool:
        results = pool.map(_worker, [(str(path), n) for n in range(24)])
    assert sum(results) == 5
    spent = ledger_at(path, daily=0.5).check()
    assert spent.today_usd <= 0.5 + 1e-9


# -- ledger: window, refusals, settle ------------------------------------------------------------


def test_the_daily_window_is_the_utc_date_not_the_local_one(path: Path) -> None:
    """23:30 UTC is already the next day at +14:00; a reservation made then is still 'today'
    until 00:00 UTC, whatever zone the clock reports in."""
    plus14 = timezone(timedelta(hours=14))
    late = datetime(2026, 12, 4, 23, 30, tzinfo=UTC)
    ledger_at(path, now=late.astimezone(plus14)).reserve(model=MODEL, worst_case_usd=1.0)
    # Same UTC day (23:59 UTC): it counts.
    same_day = datetime(2026, 12, 4, 23, 59, tzinfo=UTC).astimezone(plus14)
    assert ledger_at(path, now=same_day).check().today_usd == 1.0
    # 00:00 UTC next day: a fresh daily window, total unchanged.
    next_day = datetime(2026, 12, 5, 0, 0, tzinfo=UTC).astimezone(plus14)
    spent = ledger_at(path, now=next_day).check()
    assert spent.today_usd == 0.0 and spent.total_usd == 1.0


def test_a_refused_reservation_writes_nothing(path: Path) -> None:
    ledger = ledger_at(path, daily=1.0)
    ledger.reserve(model=MODEL, worst_case_usd=0.9)
    before = path.read_bytes()
    with pytest.raises(CapReached):
        ledger.reserve(model=MODEL, worst_case_usd=0.2)
    assert path.read_bytes() == before


def test_settling_below_the_worst_case_frees_room_for_the_next_call(path: Path) -> None:
    ledger = ledger_at(path, daily=1.0)
    hold = ledger.reserve(model=MODEL, worst_case_usd=0.9)
    with pytest.raises(CapReached):
        ledger.reserve(model=MODEL, worst_case_usd=0.5)
    cost = ledger.settle(hold, {"input_tokens": 10, "output_tokens": 10})
    assert 0 < cost < 0.9
    ledger.reserve(model=MODEL, worst_case_usd=0.5)  # fits now


def test_usage_that_cannot_be_priced_keeps_the_worst_case(path: Path) -> None:
    ledger = ledger_at(path)
    hold = ledger.reserve(model="no-such-model-xyz", worst_case_usd=0.7)
    assert ledger.settle(hold, {"input_tokens": 1, "output_tokens": 1}) == 0.7
    assert ledger.check().total_usd == 0.7


def test_an_errored_call_stays_counted_against_both_caps(path: Path) -> None:
    ledger = ledger_at(path, daily=1.0, total=1.0)
    hold = ledger.reserve(model=MODEL, worst_case_usd=1.0)
    ledger.settle(hold, None)
    with pytest.raises(CapReached):
        ledger.reserve(model=MODEL, worst_case_usd=0.01)
    assert ledger.check().total_usd == 1.0


def test_a_ledger_path_that_is_a_directory_is_unavailable(tmp_path: Path) -> None:
    ledger = ledger_at(tmp_path)
    with pytest.raises(LedgerUnavailable):
        ledger.check()
    with pytest.raises(LedgerUnavailable):
        ledger.reserve(model=MODEL, worst_case_usd=0.01)


def test_a_ledger_that_loses_a_line_to_garbage_stays_unavailable(path: Path) -> None:
    ledger = ledger_at(path)
    ledger.reserve(model=MODEL, worst_case_usd=0.1)
    with path.open("a") as handle:
        handle.write("{not json\n")
    with pytest.raises(LedgerUnavailable):
        ledger.reserve(model=MODEL, worst_case_usd=0.1)
    with pytest.raises(LedgerUnavailable):
        ledger.check()


def test_the_ledger_never_creates_its_file_or_directory(tmp_path: Path) -> None:
    missing = tmp_path / "gone" / "ledger.jsonl"
    ledger = ledger_at(missing)
    for call in (
        lambda: ledger.check(),
        lambda: ledger.reserve(model=MODEL, worst_case_usd=0.01),
    ):
        with pytest.raises(LedgerUnavailable):
            call()
    assert not missing.exists() and not missing.parent.exists()


# -- config --------------------------------------------------------------------------------------


def env(tmp_path: Path, **extra: str) -> dict[str, str]:
    (tmp_path / "volume").mkdir(exist_ok=True)
    return {
        "HOSTED": "1",
        "HOSTED_LEDGER_PATH": str(tmp_path / "volume" / "ledger.jsonl"),
        "HOSTED_STORE_DIR": str(tmp_path / "volume"),
        "HOSTED_CASSETTES": str(tmp_path / "cassettes"),
        **extra,
    }


@pytest.mark.parametrize("value", ["0", "true", "yes", "", "2"])
def test_only_hosted_1_starts_the_proxy(tmp_path: Path, value: str) -> None:
    with pytest.raises(StartupRefused):
        settings_from(env(tmp_path, HOSTED=value))


@pytest.mark.parametrize("value", ["0", "true", "yes", "on", "", "2", " 1"])
def test_live_needs_exactly_hosted_live_1(tmp_path: Path, value: str) -> None:
    assert settings_from(env(tmp_path, HOSTED_LIVE=value)).live_at_start is False
    assert settings_from(env(tmp_path, HOSTED_LIVE="1")).live_at_start is True


@pytest.mark.parametrize("name", ["HOSTED_LEDGER_PATH", "HOSTED_STORE_DIR", "HOSTED_CASSETTES"])
def test_each_required_variable_is_required(tmp_path: Path, name: str) -> None:
    e = env(tmp_path)
    del e[name]
    with pytest.raises(StartupRefused):
        settings_from(e)
    e[name] = ""
    with pytest.raises(StartupRefused):
        settings_from(e)


def test_record_mode_is_refused_even_with_live_on(tmp_path: Path) -> None:
    with pytest.raises(StartupRefused):
        settings_from(env(tmp_path, LLM_MODE="record", HOSTED_LIVE="1"))


def test_the_repo_itself_is_refused_for_ledger_and_store_and_nothing_is_created() -> None:
    repo = Path(__file__).resolve().parents[3]
    base = {
        "HOSTED": "1",
        "HOSTED_CASSETTES": "/srv/cassettes",
        "HOSTED_LEDGER_PATH": "/srv/volume/ledger.jsonl",
        "HOSTED_STORE_DIR": "/srv/volume",
    }
    inside = repo / "never-created-by-h1-tw"
    with pytest.raises(StartupRefused):
        settings_from({**base, "HOSTED_LEDGER_PATH": str(inside / "ledger.jsonl")})
    with pytest.raises(StartupRefused):
        settings_from({**base, "HOSTED_STORE_DIR": str(inside)})
    assert not inside.exists()


# -- proxy ---------------------------------------------------------------------------------------


class Rig:
    def __init__(
        self,
        tmp: Path,
        *,
        daily: float = 5.0,
        total: float = 20.0,
        live: bool = True,
        ledger: bool = True,
    ) -> None:
        self.root = tmp / "cassettes"
        (self.root / "assistant-smoke").mkdir(parents=True)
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
            suites=("assistant-smoke",),
            daily_cap_usd=daily,
            total_cap_usd=total,
            live_at_start=live,
            port=0,
        )
        self.calls: list[httpx.Request] = []
        self.status = 200
        self.proxy = HostedProxy(
            self.settings,
            HostedLedger(self.ledger_path, daily_cap_usd=daily, total_cap_usd=total),
            key=lambda: FAKE_KEY,
            upstream_url="https://upstream.invalid",
            transport=httpx.MockTransport(self._reply),
        )
        self.client = TestClient(create_app(self.proxy))

    def _reply(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        if self.status == 200:
            return httpx.Response(
                200,
                json={"usage": {"input_tokens": 5, "output_tokens": 5}, "content": []},
            )
        return httpx.Response(self.status, json={"error": {"message": "overloaded"}})

    def post(self, text: str, max_tokens: int = 100) -> httpx.Response:
        payload: dict[str, Any] = {
            "model": MODEL,
            "max_tokens": max_tokens,
            "messages": [{"role": "user", "content": text}],
        }
        return self.client.post("/v1/messages", json=payload, headers=HEADERS)

    def files(self) -> set[Path]:
        return {p for p in self.root.parent.rglob("*") if p.is_file()}


def is_resting(response: httpx.Response) -> bool:
    data = response.json()
    return (
        response.status_code == 400
        and data["isError"] is True
        and data["errorCategory"] == "business"
        and data["isRetryable"] is False
        and RESTING in data["message"]
    )


def test_calls_that_error_exhaust_the_daily_cap_and_no_call_crosses_it(tmp_path: Path) -> None:
    """Each errored call is kept at its worst case, so a cap of 2.5 worst cases admits exactly 2
    upstream calls; every later request is 'resting' and never reaches upstream."""
    probe = len(
        json.dumps(
            {"model": MODEL, "max_tokens": 8_000, "messages": [{"role": "user", "content": "q0"}]}
        ).encode()
    )
    worst = worst_case_usd(MODEL, probe, 8_000)
    rig = Rig(tmp_path, daily=worst * 2.5, total=100.0)
    rig.status = 529
    results = [rig.post(f"q{n}", max_tokens=8_000) for n in range(6)]
    assert len(rig.calls) == 2
    assert [r.status_code for r in results[:2]] == [529, 529]
    assert all(is_resting(r) for r in results[2:])
    spent = HostedLedger(rig.ledger_path, daily_cap_usd=1e9, total_cap_usd=1e9).check()
    assert spent.today_usd <= worst * 2.5


def test_the_total_cap_alone_makes_the_demo_rest(tmp_path: Path) -> None:
    rig = Rig(tmp_path, daily=100.0, total=0.0)
    assert is_resting(rig.post("a miss"))
    assert rig.calls == []


def test_a_missing_ledger_at_a_miss_calls_nothing_and_creates_nothing(tmp_path: Path) -> None:
    rig = Rig(tmp_path, ledger=False)
    before = rig.files()
    assert is_resting(rig.post("a miss"))
    assert rig.calls == [] and not rig.ledger_path.exists() and rig.files() == before


def test_with_everything_off_a_recording_still_replays_and_a_miss_rests(tmp_path: Path) -> None:
    """Flag file set, total cap 0, ledger missing: the cassette hit is still served at $0."""
    rig = Rig(tmp_path, total=0.0, ledger=False)
    (rig.store / LIVE_OFF_FLAG).touch()
    payload: dict[str, Any] = {
        "model": MODEL,
        "max_tokens": 100,
        "messages": [{"role": "user", "content": "recorded"}],
    }
    key = match_key("POST", "/v1/messages", HEADERS, scrub(payload))
    h = request_hash(key)
    cassette = Cassette(
        hash=h,
        suite="assistant-smoke",
        recorded_at="2026-12-01T00:00:00+00:00",
        match=key,
        status=200,
        content_type="application/json",
        kind="json",
        body='{"content": "REC"}',
        model=MODEL,
        usage={"input_tokens": 1, "output_tokens": 1},
        cost_usd=0.0,
        test_id=None,
        seq=None,
    )
    (rig.root / "assistant-smoke" / f"{h}.json").write_text(cassette.to_json())
    hit = rig.post("recorded")
    assert hit.status_code == 200 and "REC" in hit.text
    assert is_resting(rig.post("a miss"))
    assert rig.calls == [] and not rig.ledger_path.exists()


def test_the_status_route_follows_the_flag_file_and_the_cap(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    assert rig.client.get("/_northwind/hosted").json() == {"live": True}
    (rig.store / LIVE_OFF_FLAG).touch()
    assert rig.client.get("/_northwind/hosted").json() == {"live": False}
    (rig.store / LIVE_OFF_FLAG).unlink()
    (tmp_path / "second").mkdir()
    capped = Rig(tmp_path / "second", total=0.0)
    assert capped.client.get("/_northwind/hosted").json() == {"live": False}


def test_the_key_is_in_no_response_or_log_line_on_any_path(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    rig = Rig(tmp_path)
    seen: list[str] = []
    # live success, upstream error status, resting (flag), refused credential, status route
    seen.append(rig.post("one").text)
    rig.status = 500
    seen.append(rig.post("two").text)
    (rig.store / LIVE_OFF_FLAG).touch()
    seen.append(rig.post("three").text)
    seen.append(rig.client.get("/_northwind/hosted").text)
    seen.append(rig.client.post("/v1/messages", json={}, headers={"x-api-key": "other"}).text)
    assert all(FAKE_KEY not in text and FAKE_KEY[:16] not in text for text in seen)
    assert FAKE_KEY not in caplog.text and FAKE_KEY[:16] not in caplog.text


def test_a_miss_writes_nothing_under_the_cassette_root(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    rig.post("a live miss")
    rig.status = 529
    rig.post("an errored miss")
    assert not [p for p in rig.root.rglob("*") if p.is_file()]


# -- stack ---------------------------------------------------------------------------------------


class _Spawned:
    def __init__(self) -> None:
        self.argv: list[list[str]] = []

    def __call__(self, argv: list[str], env: dict[str, str]) -> Any:
        self.argv.append(argv)
        raise AssertionError("nothing may be spawned on a refusal")


def test_the_stack_refuses_the_key_and_never_prints_it(capsys: pytest.CaptureFixture[str]) -> None:
    spawn = _Spawned()
    code = stack.main({"HOSTED": "1", KEY_ENV: FAKE_KEY}, spawn=spawn, sleep=lambda _s: None)
    out = capsys.readouterr()
    assert code == 2 and spawn.argv == []
    assert FAKE_KEY not in out.out + out.err


@pytest.mark.parametrize("hosted", [None, "0", "true"])
def test_the_stack_refuses_anything_but_hosted_1(hosted: str | None) -> None:
    spawn = _Spawned()
    environ = {} if hosted is None else {"HOSTED": hosted}
    assert stack.main(environ, spawn=spawn, sleep=lambda _s: None) == 2
    assert spawn.argv == []


def test_child_env_never_carries_the_key_when_it_is_absent() -> None:
    env_out = stack.child_env({"HOSTED": "1", "PATH": "/bin"}, "token")
    assert KEY_ENV not in env_out
