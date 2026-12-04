"""HandoffQueuePort fake: the staff handoff queue (row #23, SA-06; a stub for `mcp-cases`, row #19).

Two writes, each with an idempotency key and `dry_run` (hard rule 9):
- `open_handoff` reserves a reference (`H000001`, ...) for an identity. Its fingerprint is the
  identity, so the same key always gets the first reference back: one open handoff per identity.
- `file_case` queues the built case once, under its reference. Its fingerprint is the case's
  code-filled fields, so a retry whose summary differs gets the first case back.
Card data anywhere in a case is refused before anything is stored or hashed, as in `fakes/cases.py`.
The queue lives on a `HandoffState` that several instances can share.

OPS-1 part 2 (decision 0029 §3): `JournalledHandoffQueue` keeps the queue across restarts for the
demo staff console. Each committed write is one fsynced JSON line; at start the lines are replayed
through the queue's own calls, so the references, the cases and the idempotency records come back
exactly as they were. A journal that cannot be written never fails a handoff: the write is dropped,
logged and counted.
"""

from __future__ import annotations

import fcntl
import json
import logging
import os
import re
import unicodedata
from dataclasses import asdict, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from northwind_backend.errors import Ok, Result, validation
from northwind_backend.fakes._base import (
    CARD_DATA_REFUSED,
    Effect,
    FakeService,
    FakeState,
    card_data_in,
)
from northwind_backend.handoff import REFERENCE, HandoffCase, Identity
from northwind_backend.idempotency import fingerprint
from northwind_common.cards import argument_texts, contains_card_data, holds_card_data
from northwind_common.trace import after_torn_line, open_store_file

log = logging.getLogger(__name__)

# A journalled reference, as `_journal` writes it (sorted keys, no spaces).
_JOURNALLED = re.compile(rb'"reference":"H(\d{6})"')

HANDOFF_SCOPES = frozenset({"open_handoff", "file_case"})
UNKNOWN_REFERENCE = validation("unknown_reference", "No open handoff has that reference.")


class HandoffState(FakeState):
    def __init__(self) -> None:
        super().__init__()
        self.opened: dict[str, Identity] = {}
        self.cases: dict[str, HandoffCase] = {}
        # OPS-1 part 2: when each reference was opened (ISO 8601, UTC), for the staff console.
        self.opened_at: dict[str, str] = {}
        # The highest reference number issued. A durable journal restores it, so a line skipped on
        # replay never renumbers the handoffs after it.
        self.issued = 0


def _code_fields(case: HandoffCase) -> dict[str, Any]:
    """What idempotency compares: everything code filled in. The summary, the correlation ID and
    `summary_missing` are left out, as in `CaseDraft.code_fields`."""
    body = asdict(case)
    for name in ("summary", "summary_source", "correlation_id", "dry_run"):
        body.pop(name)
    body["flags"] = [flag for flag in case.flags if flag != "summary_missing"]
    return body


def _holds_card_data(case: HandoffCase) -> bool:
    body = asdict(case)
    texts = list(argument_texts(body))
    return (
        any(
            contains_card_data(text) or contains_card_data(unicodedata.normalize("NFKC", text))
            for text in texts
        )
        or card_data_in(*texts)
        or holds_card_data(body)
    )


class HandoffQueueFake(FakeService):
    def __init__(self, *, state: HandoffState, scopes: frozenset[str] = HANDOFF_SCOPES) -> None:
        super().__init__(scopes, state)
        self.state = state

    def open_handoff(
        self, *, idempotency_key: str, identity: Identity, dry_run: bool = False
    ) -> Result[str]:
        refused = self._admit("open_handoff", idempotency_key, identity.ref)
        if refused is not None:
            return refused

        request = asdict(identity)
        if dry_run:
            # Security review L3 and re-review N9: a dry run predicts the real call, from the
            # idempotency store itself: the first reference, a conflict, or the next new one.
            known: Result[str] | None = self._store.replay(
                idempotency_key, fingerprint("open_handoff", request)
            )
            if known is not None:
                return known

        def effect(dry: bool) -> Result[str]:
            reference = f"H{self.state.issued + 1:06d}"
            if not dry:
                self.state.issued += 1
                self.state.opened[reference] = identity
                self.state.opened_at[reference] = datetime.now(UTC).isoformat()
                self._effects.append(Effect("open_handoff", reference))
            return Ok(reference)

        return self._commit("open_handoff", idempotency_key, request, dry_run, effect)

    def file_case(
        self, *, idempotency_key: str, case: HandoffCase, dry_run: bool = False
    ) -> Result[HandoffCase]:
        refused = self._admit("file_case", idempotency_key) or (
            CARD_DATA_REFUSED if _holds_card_data(case) else None
        )
        if refused is not None:
            return refused
        if not REFERENCE.fullmatch(case.reference) or (
            self.state.opened.get(case.reference) != case.identity
        ):
            return UNKNOWN_REFERENCE

        def effect(dry: bool) -> Result[HandoffCase]:
            filed = replace(case, dry_run=dry)
            if not dry:
                self.state.cases[case.reference] = filed
                self._effects.append(Effect("file_case", case.reference))
            return Ok(filed)

        return self._commit("file_case", idempotency_key, _code_fields(case), dry_run, effect)


class JournalledHandoffQueue(HandoffQueueFake):
    """The queue, kept in `path` (see the module docstring). Only a write that changed the state is
    journalled: a dry run, a refusal or an idempotent repeat adds nothing."""

    def __init__(
        self, *, state: HandoffState, path: Path, scopes: frozenset[str] = HANDOFF_SCOPES
    ) -> None:
        super().__init__(state=state, scopes=scopes)
        self.path = path
        self.dropped = 0  # journal writes that failed
        self.skipped = 0  # journal lines that could not be replayed
        self._replaying = True
        try:
            self._replay()
        finally:
            self._replaying = False

    def _replay(self) -> None:
        if not self.path.exists():
            return
        with os.fdopen(open_store_file(self.path), "rb") as handle:
            for raw in handle:
                if not raw.strip():
                    continue
                try:
                    line = json.loads(raw.decode("utf-8"))
                    key = str(line["key"])
                    done: Result[str] | Result[HandoffCase]
                    if line["op"] == "open_handoff":
                        self._restore_number(line.get("reference"))
                        done = super().open_handoff(
                            idempotency_key=key, identity=Identity(**line["identity"])
                        )
                        self._restore_time(done, line.get("at"))
                    elif line["op"] == "file_case":
                        done = super().file_case(
                            idempotency_key=key, case=HandoffCase.from_dict(line["case"])
                        )
                    else:
                        raise ValueError("unknown op")
                # A damaged line is skipped alone, never the journal (security review L2).
                except (AttributeError, KeyError, TypeError, ValueError):
                    self.skipped += 1
                    continue
                if not isinstance(done, Ok):
                    self.skipped += 1
        if self.skipped:
            log.error("handoff journal lines skipped: %d", self.skipped)

    def _restore_number(self, reference: Any) -> None:
        """The journalled reference is the one replay issues: a skipped line before it leaves a gap
        rather than shifting it. A line without one (older) is numbered as before."""
        if isinstance(reference, str) and REFERENCE.fullmatch(reference):
            self.state.issued = max(self.state.issued, int(reference[1:]) - 1)

    def _restore_time(self, done: Result[str], at: Any) -> None:
        """The journalled time, never the replay's: a line without one has no known time."""
        if not isinstance(done, Ok):
            return
        if isinstance(at, str) and at:
            self.state.opened_at[done.value] = at
        else:
            self.state.opened_at.pop(done.value, None)

    def _journal(self, line: dict[str, Any], locked: int | None = None) -> None:
        """One line, under the journal's lock; `locked` is a descriptor whose lock the caller
        already holds (`open_handoff`)."""
        if self._replaying:
            return
        try:
            data = (json.dumps(line, sort_keys=True, separators=(",", ":")) + "\n").encode()
            fd = (
                locked
                if locked is not None
                else open_store_file(self.path, os.O_RDWR | os.O_APPEND | os.O_CREAT)
            )
            try:
                if locked is None:
                    fcntl.flock(fd, fcntl.LOCK_EX)
                os.write(fd, after_torn_line(fd) + data)
                os.fsync(fd)
            finally:
                if locked is None:
                    os.close(fd)
        except (OSError, TypeError, ValueError) as error:
            self.dropped += 1
            log.error("handoff journal write dropped: %s", type(error).__name__)

    def _catch_up(self, fd: int) -> None:
        """Under the lock: the highest reference any process journalled, so two gateways on one
        store never give out the same one (security review L4)."""
        data = os.pread(fd, os.fstat(fd).st_size, 0)
        issued = [int(n) for n in _JOURNALLED.findall(data)]
        if issued:
            self.state.issued = max(self.state.issued, max(issued))

    def open_handoff(
        self, *, idempotency_key: str, identity: Identity, dry_run: bool = False
    ) -> Result[str]:
        if dry_run or self._replaying:
            return super().open_handoff(
                idempotency_key=idempotency_key, identity=identity, dry_run=dry_run
            )
        fd: int | None = None
        try:
            fd = open_store_file(self.path, os.O_RDWR | os.O_APPEND | os.O_CREAT)
            fcntl.flock(fd, fcntl.LOCK_EX)
            self._catch_up(fd)
        except OSError as error:
            log.error("handoff journal unreadable: %s", type(error).__name__)
            if fd is not None:
                os.close(fd)
                fd = None
        try:
            before = len(self.state.opened)
            result = super().open_handoff(idempotency_key=idempotency_key, identity=identity)
            if isinstance(result, Ok) and len(self.state.opened) > before:
                line = {
                    "op": "open_handoff",
                    "key": idempotency_key,
                    "identity": asdict(identity),
                    "reference": result.value,
                    "at": self.state.opened_at.get(result.value),
                }
                self._journal(line, fd)
            return result
        finally:
            if fd is not None:
                os.close(fd)  # also releases the flock

    def file_case(
        self, *, idempotency_key: str, case: HandoffCase, dry_run: bool = False
    ) -> Result[HandoffCase]:
        before = self.state.cases.get(case.reference)
        result = super().file_case(idempotency_key=idempotency_key, case=case, dry_run=dry_run)
        after = self.state.cases.get(case.reference)
        if not dry_run and isinstance(result, Ok) and after is not None and after is not before:
            self._journal({"op": "file_case", "key": idempotency_key, "case": asdict(after)})
        return result


__all__ = [
    "HANDOFF_SCOPES",
    "HandoffQueueFake",
    "HandoffState",
    "JournalledHandoffQueue",
    "UNKNOWN_REFERENCE",
]
