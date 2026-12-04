"""The hosted demo's spend ledger: a daily and a total cap (H-1, decision 0030).

Spend code. One JSON line per event in a file of its own on the server (a named Docker volume,
never inside a checkout), separate from the development ledger:

- `reserve` {id, ts, model, amount_usd}: written when a call is admitted, at the call's worst case.
- `settle` {id, ts, cost_usd}: written when the call ends.

A reservation counts at its worst case until it is settled with the call's real usage. A call that
errors, is cut off or ends with no usage is settled at the worst case, so its reservation is kept,
never released: a hosted call that may have been billed is always counted (the user's rule).

Admission and reservation are one step under one lock: a thread lock for this process and an
exclusive `flock` on the ledger file itself, so concurrent callers in any process cannot jointly
cross a cap. Both caps are checked against what is spent plus what is reserved and not yet settled.
The daily window is the UTC date of each reservation.

The ledger never creates its file. A missing, unreadable or malformed ledger is `LedgerUnavailable`,
which the proxy reads as "live is off", never as "$0 spent". The runbook's one-time init step
creates the file.
"""

from __future__ import annotations

import fcntl
import json
import math
import os
import secrets
import threading
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from northwind_llm_replay.pricing import cost_usd

Clock = Callable[[], datetime]


class LedgerUnavailable(Exception):  # noqa: N818 - a state, read as "live is off"
    """The ledger file is missing, unreadable or malformed. Holds no path or content."""


class CapReached(Exception):  # noqa: N818 - a state, read as "the demo is resting"
    """The call's worst case would cross the daily or the total cap. Nothing was reserved."""


@dataclass(frozen=True)
class Hold:
    id: str
    model: str
    amount_usd: float


@dataclass(frozen=True)
class Spend:
    today_usd: float
    total_usd: float


def checked_cap(name: str, value: float) -> float:
    """NaN compares false against everything, so a NaN cap would admit any call."""
    if not math.isfinite(value) or value < 0:
        raise ValueError(f"{name} must be a finite, non-negative number")
    return value


def utc_now() -> datetime:
    return datetime.now(UTC)


class HostedLedger:
    def __init__(
        self,
        path: Path,
        *,
        daily_cap_usd: float,
        total_cap_usd: float,
        clock: Clock = utc_now,
    ) -> None:
        self.path = path
        self.daily_cap_usd = checked_cap("HOSTED_DAILY_CAP_USD", daily_cap_usd)
        self.total_cap_usd = checked_cap("HOSTED_TOTAL_CAP_USD", total_cap_usd)
        self._clock = clock
        self._thread_lock = threading.Lock()

    @contextmanager
    def _locked(self) -> Iterator[int]:
        """The ledger file, opened read-write without O_CREAT and locked exclusively."""
        with self._thread_lock:
            try:
                fd = os.open(self.path, os.O_RDWR | os.O_APPEND | os.O_NOFOLLOW)
            except OSError as error:
                raise LedgerUnavailable from error
            try:
                fcntl.flock(fd, fcntl.LOCK_EX)
                yield fd
            except OSError as error:
                # A lock, read, write or fsync that fails (ENOSPC, EIO): unavailable, so the
                # caller rests and latches, never a bare error (security review L4).
                raise LedgerUnavailable from error
            finally:
                os.close(fd)  # closing releases the lock

    @staticmethod
    def _read(fd: int) -> list[dict[str, Any]]:
        os.lseek(fd, 0, os.SEEK_SET)
        chunks: list[bytes] = []
        while piece := os.read(fd, 1 << 16):
            chunks.append(piece)
        entries: list[dict[str, Any]] = []
        try:
            for line in b"".join(chunks).decode("utf-8").splitlines():
                if line.strip():
                    entry = json.loads(line)
                    if not isinstance(entry, dict):
                        raise ValueError("not an entry")
                    entries.append(entry)
        except ValueError as error:  # malformed: fail closed, never "$0 spent"
            raise LedgerUnavailable from error
        return entries

    @staticmethod
    def _append(fd: int, entry: Mapping[str, Any]) -> None:
        line = (json.dumps(entry, sort_keys=True) + "\n").encode("utf-8")
        written = os.write(fd, line)
        if written != len(line):
            raise LedgerUnavailable
        os.fsync(fd)

    def _spend(self, entries: list[dict[str, Any]]) -> Spend:
        """Spent plus reserved: each reservation at its worst case until a settle replaces it."""
        today = self._clock().astimezone(UTC).date()
        cost: dict[str, float] = {}
        day: dict[str, date] = {}
        try:
            for entry in entries:
                kind, ident = entry.get("type"), str(entry.get("id"))
                if kind == "reserve":
                    cost[ident] = float(entry["amount_usd"])
                    day[ident] = datetime.fromisoformat(str(entry["ts"])).astimezone(UTC).date()
                elif kind == "settle" and ident in cost:
                    cost[ident] = float(entry["cost_usd"])
        except (KeyError, TypeError, ValueError) as error:
            raise LedgerUnavailable from error
        if not all(math.isfinite(c) and c >= 0 for c in cost.values()):
            raise LedgerUnavailable
        total = sum(cost.values())
        today_usd = sum(c for ident, c in cost.items() if day[ident] == today)
        return Spend(today_usd=today_usd, total_usd=total)

    def check(self) -> Spend:
        """What is spent today and in total, or `LedgerUnavailable`."""
        with self._locked() as fd:
            return self._spend(self._read(fd))

    def reserve(self, *, model: str, worst_case_usd: float) -> Hold:
        """Admit a call and reserve its worst case, in one step under the lock, or raise
        `CapReached` (nothing reserved) or `LedgerUnavailable`."""
        amount = checked_cap("worst case", worst_case_usd)
        with self._locked() as fd:
            spend = self._spend(self._read(fd))
            if spend.today_usd + amount > self.daily_cap_usd:
                raise CapReached
            if spend.total_usd + amount > self.total_cap_usd:
                raise CapReached
            hold = Hold(id=secrets.token_hex(8), model=model, amount_usd=amount)
            self._append(
                fd,
                {
                    "type": "reserve",
                    "id": hold.id,
                    "ts": self._clock().astimezone(UTC).isoformat(),
                    "model": model,
                    "amount_usd": amount,
                },
            )
            return hold

    def settle(self, hold: Hold, usage: Mapping[str, Any] | None) -> float:
        """The call's real cost from its final usage, or its worst case when there is none (an
        error, a cut-off, no usage): the reservation is kept. Never more than nothing for a call
        that may have been billed."""
        cost = hold.amount_usd
        if usage is not None:
            try:
                priced = cost_usd(hold.model, usage)
            except Exception:  # noqa: BLE001 - usage that can't be priced keeps the worst case
                priced = hold.amount_usd
            if math.isfinite(priced) and priced >= 0:
                cost = priced
        with self._locked() as fd:
            self._append(
                fd,
                {
                    "type": "settle",
                    "id": hold.id,
                    "ts": self._clock().astimezone(UTC).isoformat(),
                    "cost_usd": cost,
                },
            )
        return cost
