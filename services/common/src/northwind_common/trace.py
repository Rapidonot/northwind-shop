"""OPS-1 part 2 (decision 0029): trace events, a side channel for the demo staff console.

A trace is one request's path through the shop. An entry point starts it (`tracing`), and each
component the request passes emits step events (`emit`). The trace and its ID live in a ContextVar
and go only to a sink: no prompt, agent option, tool argument or tool result ever reads them, so
nothing here can change what a model is sent (decision 0029 §1, pinned byte for byte). With no trace
started, `emit` does nothing: the eval answerer, the tests and the shop with the console off emit
nothing.

Emitting never fails a request. A sink that raises drops the event and counts it (§3).

Trace IDs are `tr-` and 12 lowercase letters, with no digits, so no card check can mistake one for
card data. Times are whole seconds (`now_iso`) or milliseconds since the trace started (`t_ms`), for
the same reason (OPS-1 part 1, security review L3).
"""

from __future__ import annotations

import errno
import fcntl
import itertools
import json
import logging
import os
import secrets
import stat
import string
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from northwind_common.cards import contains_card_data

log = logging.getLogger(__name__)

ID_PREFIX = "tr-"
ID_LETTERS = 12
# One event's line, at most. A chat message is at most 2,000 characters and an answer a few
# thousand; anything larger is dropped and counted, never cut into something misleading.
MAX_LINE_BYTES = 64_000
_TAIL_CHUNK = 65_536


class TraceSink(Protocol):
    def write(self, event: Mapping[str, Any]) -> None: ...


CARD_WITHHELD = "[card data withheld]"
NOFOLLOW = os.O_NOFOLLOW


def open_store_file(path: Path, flags: int = os.O_RDONLY, mode: int = 0o600) -> int:
    """A demo-store file, only ever the store's own: never through a symlink (security review
    L3), never a hard link to a file elsewhere or a FIFO (re-review N3). Opened non-blocking, so a
    FIFO cannot hang the open, then refused unless it is a regular file with one link."""
    fd = os.open(path, flags | NOFOLLOW | os.O_NONBLOCK, mode)
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        os.close(fd)
        raise OSError(errno.EPERM, "not the store's own regular file", str(path))
    return fd


def store_file_size(path: Path) -> int:
    """The size of a store file, 0 when it is missing or not the store's own (never followed)."""
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return 0
    return info.st_size if stat.S_ISREG(info.st_mode) and info.st_nlink == 1 else 0


def _string_leaves(value: Any) -> Iterator[str]:
    """Every string key and string value, at any depth. Numbers are left out: joined, a line's
    own counters (seq, times, token counts) would read as a card number."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping):
        for key, item in value.items():
            if isinstance(key, str):
                yield key
            yield from _string_leaves(item)
    elif isinstance(value, list | tuple):
        for item in value:
            yield from _string_leaves(item)


def _holds_card_data(text: str) -> bool:
    """Card data in the text, or in a string the JSON it encodes holds: JSON writes a newline or
    tab between digit groups as `\\n` or `\\t`, which hides a split number from the check on the
    encoded text (re-review N1). Anything that cannot be checked counts as card data (fails
    closed)."""
    try:
        if contains_card_data(text):
            return True
        if text[:1] not in ("{", "["):
            return False
        try:
            decoded = json.loads(text)
        except ValueError:
            return False
        return any(contains_card_data(leaf) for leaf in _string_leaves(decoded))
    except Exception:  # noqa: BLE001 - unchecked is withheld
        return True


def _checked_line(event: Mapping[str, Any]) -> bytes:
    """The exact line to write, checked as the last step before it is written (the user's stop-9
    decision): what is written is what was checked. A line holding card data becomes the event's
    identity and a marker; if even that fails the check, nothing is written."""
    data = _line(event)
    if not _holds_card_data(data.decode("utf-8").rstrip("\n")):
        return data
    keep = {k: event.get(k) for k in ("trace", "seq", "t_ms", "kind")}
    data = _line({**keep, "withheld": CARD_WITHHELD})
    if _holds_card_data(data.decode("utf-8").rstrip("\n")):
        raise ValueError("trace event withheld")
    return data


def _without_cards(value: Any) -> Any:
    """Card data never reaches the trace file (hard rule 1; security review M1): a string holding
    any, at any depth, is replaced whole. Model-written text (the answer, a tool's arguments) is
    written here, so the screen at the console's edge is not enough."""
    if isinstance(value, str):
        return CARD_WITHHELD if _holds_card_data(value) else value
    if isinstance(value, Mapping):
        return {
            (CARD_WITHHELD if isinstance(k, str) and _holds_card_data(k) else k): _without_cards(v)
            for k, v in value.items()
        }
    if isinstance(value, list | tuple):
        return [_without_cards(v) for v in value]
    return value


def after_torn_line(fd: int) -> bytes:
    """A newline when the file's last line was cut short (a crash mid-write), so the next line is
    not glued onto it and lost with it: the torn line is then skipped alone. Call under the file's
    lock."""
    size = os.fstat(fd).st_size
    return b"\n" if size and os.pread(fd, 1, size - 1) != b"\n" else b""


def new_trace_id() -> str:
    return ID_PREFIX + "".join(secrets.choice(string.ascii_lowercase) for _ in range(ID_LETTERS))


def now_iso() -> str:
    """UTC to the whole second, `Z`-suffixed."""
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


@dataclass
class Trace:
    """One request's trace. `emit` stamps each event with the trace ID, its sequence number and the
    milliseconds since the trace started."""

    id: str
    entry: str
    sink: TraceSink
    started: float = field(default_factory=time.monotonic)
    dropped: int = 0
    # Emitters' own bookkeeping for this trace (a tool call's name by its ID), never emitted.
    notes: dict[str, Any] = field(default_factory=dict, repr=False)
    _seq: Iterator[int] = field(default_factory=itertools.count, repr=False)

    def elapsed_ms(self) -> int:
        return int((time.monotonic() - self.started) * 1000)

    def emit(self, kind: str, node: str | None = None, **fields: Any) -> None:
        try:
            # The trace's own fields come last, so no emitter can overwrite them. Built inside the
            # try: an event that cannot be checked is dropped, never written (re-review N6).
            event: dict[str, Any] = {
                **_without_cards(fields),
                "trace": self.id,
                "seq": next(self._seq),
                "t_ms": self.elapsed_ms(),
                "kind": kind,
            }
            if node is not None:
                event["node"] = _without_cards(node)
            self.sink.write(event)
        except Exception as error:  # noqa: BLE001 - a trace never fails the request it follows
            self.dropped += 1
            log.error("trace event dropped: %s", type(error).__name__)

    def end(self, outcome: str, **fields: Any) -> None:
        """Once: a second end is ignored, so an entry point can always close what is still open."""
        if self.notes.get("ended"):
            return
        self.notes["ended"] = True
        self.emit("end", outcome=outcome, total_ms=self.elapsed_ms(), **fields)


_CURRENT: ContextVar[Trace | None] = ContextVar("northwind_trace", default=None)


def current() -> Trace | None:
    return _CURRENT.get()


def emit(kind: str, node: str | None = None, **fields: Any) -> None:
    """An event on the current trace; nothing when no trace was started."""
    trace = _CURRENT.get()
    if trace is not None:
        trace.emit(kind, node, **fields)


@contextmanager
def tracing(entry: str, sink: TraceSink | None, **fields: Any) -> Iterator[Trace | None]:
    """Starts a trace at an entry point and makes it current for the block, and for every task the
    block starts (a task copies the context it was created in). No sink: no trace, and the block
    sees None."""
    if sink is None:
        yield None
        return
    trace = Trace(new_trace_id(), entry, sink)
    token = _CURRENT.set(trace)
    trace.emit("start", node=entry, entry=entry, at=now_iso(), **fields)
    try:
        yield trace
    finally:
        try:
            _CURRENT.reset(token)
        except ValueError:  # reset from another context: leave this one with no trace
            _CURRENT.set(None)


# -- the durable sink ---------------------------------------------------------------------------


def _line(event: Mapping[str, Any]) -> bytes:
    data = (
        json.dumps(event, ensure_ascii=False, separators=(",", ":"), sort_keys=True) + "\n"
    ).encode("utf-8")
    if len(data) > MAX_LINE_BYTES:
        raise ValueError("trace event too large")
    return data


def _parse(lines: list[bytes]) -> list[dict[str, Any]]:
    """Whole JSON objects only: a torn or foreign line is skipped, never guessed at."""
    out: list[dict[str, Any]] = []
    for raw in lines:
        if not raw.strip():
            continue
        try:
            value = json.loads(raw)
        except ValueError:
            continue
        if isinstance(value, dict) and isinstance(value.get("trace"), str):
            out.append(value)
    return out


class JsonlTraceSink:
    """Append-only JSON lines, one per event, opened with O_APPEND and an exclusive `flock` per
    write, so several sinks or processes on one path never interleave a line. Never truncated:
    only `make demo-purge` empties the store (decision 0029 §9). Not fsynced per event, unlike the
    audit log: a trace is a view of a request, not its record."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def write(self, event: Mapping[str, Any]) -> None:
        data = _checked_line(event)
        fd = open_store_file(self.path, os.O_RDWR | os.O_APPEND | os.O_CREAT)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            os.write(fd, after_torn_line(fd) + data)
        finally:
            os.close(fd)  # also releases the flock

    def size(self) -> int:
        return store_file_size(self.path)

    def read_from(
        self, offset: int, limit_bytes: int = 1_048_576
    ) -> tuple[list[dict[str, Any]], int]:
        """The whole lines written from `offset` on, at most about `limit_bytes` of them, and the
        offset to read from next. A line still being written is left for the next read. An offset
        past the end means the file was emptied (`make demo-purge`): read again from the start."""
        if offset < 0:
            offset = 0
        try:
            with os.fdopen(open_store_file(self.path), "rb") as handle:
                if offset > os.fstat(handle.fileno()).st_size:
                    offset = 0
                handle.seek(offset)
                data = handle.read(limit_bytes)
        except FileNotFoundError:
            return [], 0
        end = data.rfind(b"\n")
        if end < 0:
            return [], offset
        return _parse(data[: end + 1].split(b"\n")), offset + end + 1

    def read_tail(self, limit_events: int) -> list[dict[str, Any]]:
        """The newest `limit_events` events, oldest first, read from the end of the file so a
        lifetime of history costs only what is shown."""
        if limit_events <= 0:
            return []
        try:
            fd = open_store_file(self.path)
        except FileNotFoundError:
            return []
        try:
            size = os.fstat(fd).st_size
            chunk = _TAIL_CHUNK
            while True:
                start = max(0, size - chunk)
                data = os.pread(fd, size - start, start)
                lines = data.split(b"\n")
                if start > 0:
                    lines = lines[1:]  # the first may be cut
                events = _parse(lines)
                if start == 0 or len(events) > limit_events:
                    return events[-limit_events:]
                chunk *= 4
        finally:
            os.close(fd)


__all__ = [
    "CARD_WITHHELD",
    "ID_PREFIX",
    "JsonlTraceSink",
    "MAX_LINE_BYTES",
    "Trace",
    "TraceSink",
    "after_torn_line",
    "current",
    "emit",
    "new_trace_id",
    "now_iso",
    "open_store_file",
    "store_file_size",
    "tracing",
]
