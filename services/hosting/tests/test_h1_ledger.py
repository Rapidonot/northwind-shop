"""H-1: the hosted ledger is spend code (the user's addition 1, 2026-12-04).

Admission and reservation are one locked step with a worst case per call; both caps hold under
parallel callers; a reservation is kept when the call errors; a missing ledger is never "$0 spent"
and is never created. Each test names the mutant it catches (the fail-first log runs them).
"""

from __future__ import annotations

import fcntl
import json
import math
import os
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from northwind_hosting.ledger import CapReached, HostedLedger, LedgerUnavailable
from northwind_llm_replay.pricing import cost_usd

pytestmark = pytest.mark.req("H-1")

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
MODEL = "claude-sonnet-5-5"


def ledger_at(
    path: Path, *, daily: float = 5.0, total: float = 20.0, now: datetime = NOW
) -> HostedLedger:
    return HostedLedger(path, daily_cap_usd=daily, total_cap_usd=total, clock=lambda: now)


@pytest.fixture
def path(tmp_path: Path) -> Path:
    p = tmp_path / "ledger.jsonl"
    p.touch()  # the runbook's one-time init
    return p


def lines(path: Path) -> list[dict[str, object]]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


# -- a missing ledger is live off, never $0 spent --


def test_a_missing_ledger_admits_nothing_and_is_never_created(tmp_path: Path) -> None:
    """Mutant: open with O_CREAT (or treat missing as empty)."""
    missing = tmp_path / "ledger.jsonl"
    ledger = ledger_at(missing)
    with pytest.raises(LedgerUnavailable):
        ledger.reserve(model=MODEL, worst_case_usd=0.01)
    with pytest.raises(LedgerUnavailable):
        ledger.check()
    assert not missing.exists()


def test_a_malformed_ledger_admits_nothing(path: Path) -> None:
    path.write_text('{"type": "reserve", "id": "a", "ts": "2026-12-04T00:00:00+00:00"}\nnot json\n')
    with pytest.raises(LedgerUnavailable):
        ledger_at(path).reserve(model=MODEL, worst_case_usd=0.01)


@pytest.mark.parametrize("amount", ["NaN", "-1", "Infinity"])
def test_a_bad_amount_in_the_ledger_admits_nothing(path: Path, amount: str) -> None:
    path.write_text(
        json.dumps(
            {
                "type": "reserve",
                "id": "a",
                "ts": NOW.isoformat(),
                "model": MODEL,
                "amount_usd": float(amount),
            }
        )
        + "\n"
    )
    with pytest.raises(LedgerUnavailable):
        ledger_at(path).reserve(model=MODEL, worst_case_usd=0.01)


@pytest.mark.parametrize("cap", [math.nan, -1.0, math.inf])
def test_a_bad_cap_is_refused(path: Path, cap: float) -> None:
    with pytest.raises(ValueError):
        HostedLedger(path, daily_cap_usd=cap, total_cap_usd=20.0)
    with pytest.raises(ValueError):
        HostedLedger(path, daily_cap_usd=5.0, total_cap_usd=cap)


# -- the caps --


def test_the_daily_cap_stops_a_call_that_would_cross_it(path: Path) -> None:
    """Mutant: drop the daily comparison."""
    ledger = ledger_at(path, daily=1.0, total=100.0)
    ledger.reserve(model=MODEL, worst_case_usd=0.6)
    with pytest.raises(CapReached):
        ledger.reserve(model=MODEL, worst_case_usd=0.5)
    assert len(lines(path)) == 1  # nothing reserved for the refused call


def test_the_total_cap_stops_a_call_that_would_cross_it(path: Path) -> None:
    """Mutant: drop the total comparison."""
    ledger = ledger_at(path, daily=100.0, total=1.0)
    ledger.reserve(model=MODEL, worst_case_usd=0.6)
    with pytest.raises(CapReached):
        ledger.reserve(model=MODEL, worst_case_usd=0.5)


def test_a_call_that_lands_exactly_on_a_cap_is_admitted(path: Path) -> None:
    """Mutant: `>` becomes `>=` (on either cap). Exactly on the cap does not cross it."""
    ledger = ledger_at(path, daily=1.0, total=1.0)
    ledger.reserve(model=MODEL, worst_case_usd=0.5)
    ledger.reserve(model=MODEL, worst_case_usd=0.5)
    with pytest.raises(CapReached):
        ledger.reserve(model=MODEL, worst_case_usd=0.000001)


def test_yesterday_counts_toward_the_total_but_not_today(path: Path) -> None:
    """Mutant: the daily window ignores the date (or uses local time, or the wrong day)."""
    yesterday = ledger_at(path, daily=1.0, total=10.0, now=NOW - timedelta(days=1))
    yesterday.reserve(model=MODEL, worst_case_usd=0.9)
    today = ledger_at(path, daily=1.0, total=10.0)
    assert today.check().today_usd == 0.0
    assert today.check().total_usd == pytest.approx(0.9)
    today.reserve(model=MODEL, worst_case_usd=0.9)  # today has its own room
    with pytest.raises(CapReached):
        today.reserve(model=MODEL, worst_case_usd=0.2)


def test_the_day_turns_at_utc_midnight(path: Path) -> None:
    """Mutant: the window is the local date. 23:30 UTC and 00:30 UTC are different days."""
    late = datetime(2026, 12, 4, 23, 30, tzinfo=UTC)
    ledger_at(path, daily=1.0, now=late).reserve(model=MODEL, worst_case_usd=0.9)
    next_day = ledger_at(path, daily=1.0, now=late + timedelta(hours=1))
    assert next_day.check().today_usd == 0.0
    same_day_other_zone = ledger_at(
        path, daily=1.0, now=late.astimezone(__import__("zoneinfo").ZoneInfo("Asia/Kolkata"))
    )
    assert same_day_other_zone.check().today_usd == pytest.approx(0.9)


# -- reservations and settlement --


def test_an_open_reservation_counts_at_its_worst_case(path: Path) -> None:
    """Mutant: only settled costs count."""
    ledger = ledger_at(path, daily=1.0)
    ledger.reserve(model=MODEL, worst_case_usd=0.8)
    assert ledger.check().today_usd == pytest.approx(0.8)
    with pytest.raises(CapReached):
        ledger.reserve(model=MODEL, worst_case_usd=0.3)


def test_an_errored_call_keeps_its_reservation(path: Path) -> None:
    """Mutant: settle(None) releases at zero (as the dev proxy does for a call never sent)."""
    ledger = ledger_at(path, daily=1.0)
    hold = ledger.reserve(model=MODEL, worst_case_usd=0.8)
    assert ledger.settle(hold, None) == pytest.approx(0.8)
    assert ledger.check().today_usd == pytest.approx(0.8)
    with pytest.raises(CapReached):
        ledger.reserve(model=MODEL, worst_case_usd=0.3)


def test_a_settled_call_counts_its_real_cost(path: Path) -> None:
    ledger = ledger_at(path, daily=1.0)
    hold = ledger.reserve(model=MODEL, worst_case_usd=0.8)
    usage = {"input_tokens": 1000, "output_tokens": 200}
    real = ledger.settle(hold, usage)
    assert real == pytest.approx(cost_usd(MODEL, usage))
    assert ledger.check().today_usd == pytest.approx(real)
    ledger.reserve(model=MODEL, worst_case_usd=0.8)  # room again


def test_a_settle_after_the_ledger_is_gone_raises_and_creates_nothing(path: Path) -> None:
    ledger = ledger_at(path)
    hold = ledger.reserve(model=MODEL, worst_case_usd=0.1)
    path.unlink()
    with pytest.raises(LedgerUnavailable):
        ledger.settle(hold, None)
    assert not path.exists()


# -- parallel callers at the cap --


@pytest.mark.parametrize("cap_name", ["daily", "total"])
def test_parallel_calls_at_the_cap_never_cross_it(path: Path, cap_name: str) -> None:
    """Fail-first: 40 callers on 8 separate ledger objects (no shared thread lock, so only the
    file lock serialises them) race for room for 5 calls. Exactly 5 are admitted. Mutant: reserve
    outside the lock (read, then lock to append)."""
    caps = {"daily": (0.5, 100.0), "total": (100.0, 0.5)}[cap_name]
    ledgers = [ledger_at(path, daily=caps[0], total=caps[1]) for _ in range(8)]
    admitted: list[int] = []
    refused: list[int] = []
    start = threading.Barrier(40)

    def call(n: int) -> None:
        start.wait()
        try:
            ledgers[n % 8].reserve(model=MODEL, worst_case_usd=0.1)
            admitted.append(n)
        except CapReached:
            refused.append(n)

    threads = [threading.Thread(target=call, args=(n,)) for n in range(40)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(admitted) == 5
    assert len(refused) == 35
    spent = ledgers[0].check()
    assert spent.today_usd <= caps[0] + 1e-9
    assert spent.total_usd <= caps[1] + 1e-9


def test_reserve_waits_for_a_lock_held_by_anyone_else(path: Path) -> None:
    """The cross-process guard itself (advisor-reviewer finding 4): while another open file holds
    the `flock`, as another process would, a reservation waits and writes nothing; once released
    it goes through. Deterministic, unlike a race."""
    ledger = ledger_at(path)
    done = threading.Event()
    other = os.open(path, os.O_RDWR)
    try:
        fcntl.flock(other, fcntl.LOCK_EX)

        def reserve() -> None:
            ledger.reserve(model=MODEL, worst_case_usd=0.1)
            done.set()

        caller = threading.Thread(target=reserve)
        caller.start()
        assert not done.wait(0.5)
        assert path.read_bytes() == b""
        fcntl.flock(other, fcntl.LOCK_UN)
        assert done.wait(5)
        caller.join(5)
    finally:
        os.close(other)
    assert ledger.check().today_usd == pytest.approx(0.1)
