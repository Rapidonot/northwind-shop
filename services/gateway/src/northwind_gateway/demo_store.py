"""OPS-1 part 2 (decision 0029 §3): the demo staff console's durable store: one directory of JSONL
files.

- `traces.jsonl`: every trace event (`northwind_common.trace`);
- `audit.jsonl`: the hash-chained audit log, `JsonlAuditSink`, shared by the checkout and the
  handoff desk, which refuses to open a chain that does not verify;
- `handoffs.jsonl`: the handoff desk's queue (`JournalledHandoffQueue`).

Only with DEMO_STAFF_DASHBOARD on: off, nothing is written anywhere and every store stays in memory,
as before part 2. The directory is DEMO_STORE_DIR, by default `~/northwind-demo-store/`. It must be
outside every git checkout and never under `~/.northwind/`, which holds the key, the ledger and the
runner (the user's change at approval, 2026-12-03); either is refused, and the console then runs
on the in-memory stores, saying so. A store that cannot be opened or written never fails a shopper's
request (§3). Tests always point DEMO_STORE_DIR at `tmp_path`: under pytest the default directory
is never opened, so a test that turns the console on without one gets no store at all.
"""

from __future__ import annotations

import logging
import os
import sys
import tempfile
import threading
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from northwind_backend.audit import AuditSink, InMemoryAuditSink, JsonlAuditSink
from northwind_common.trace import JsonlTraceSink
from northwind_gateway.staff.flag import staff_enabled

log = logging.getLogger(__name__)

DEMO_STORE_ENV = "DEMO_STORE_DIR"
DEFAULT_DIR = "~/northwind-demo-store"
TRACES = "traces.jsonl"
AUDIT = "audit.jsonl"
HANDOFFS = "handoffs.jsonl"
FILES = (TRACES, AUDIT, HANDOFFS)
FORBIDDEN_UNDER = "~/.northwind"
UNDER_PYTEST = "PYTEST_CURRENT_TEST"  # pytest sets it while a test runs


def under_pytest() -> bool:
    """For the whole session, collection included, not only while a test runs (re-review N2):
    test modules import the app, whose checkout desk opens the audit at import."""
    return UNDER_PYTEST in os.environ or "PYTEST_VERSION" in os.environ or "pytest" in sys.modules


@dataclass(frozen=True)
class DemoStore:
    root: Path
    traces: JsonlTraceSink

    @property
    def audit(self) -> Path:
        return self.root / AUDIT

    @property
    def handoffs(self) -> Path:
        return self.root / HANDOFFS


def store_dir() -> Path | None:
    """DEMO_STORE_DIR, else the default; None under pytest with no DEMO_STORE_DIR, so no test
    reaches the real store."""
    explicit = os.environ.get(DEMO_STORE_ENV)
    if explicit:
        return Path(explicit).expanduser()
    if under_pytest():
        return None
    return Path(DEFAULT_DIR).expanduser()


def refused_reason(root: Path) -> str | None:
    """Why `root` may not hold the store, or None. Resolved first, so a symlink cannot hide it."""
    try:
        resolved = root.resolve()
    except (OSError, RuntimeError):
        return "cannot be checked"
    forbidden = Path(FORBIDDEN_UNDER).expanduser().resolve()
    # Compared casefolded too: on a case-insensitive disk ~/.NORTHWIND is the same directory.
    folded, forbidden_folded = Path(str(resolved).casefold()), Path(str(forbidden).casefold())
    if folded == forbidden_folded or folded.is_relative_to(forbidden_folded):
        return "under ~/.northwind"
    for parent in (resolved, *resolved.parents):
        try:
            inside = (parent / ".git").exists()
        except OSError:
            return "cannot be checked"  # fails closed (security review L2)
        if inside:
            return "inside a git checkout"
    # Under pytest only a test's own temp directory, even when DEMO_STORE_DIR is exported by the
    # shell or the Makefile (security review L1).
    if under_pytest() and not resolved.is_relative_to(Path(tempfile.gettempdir()).resolve()):
        return "outside the temp directory under pytest"
    return None


@lru_cache(maxsize=4)
def _open(root: Path) -> DemoStore | None:
    reason = refused_reason(root)
    if reason is not None:
        log.error("demo store refused: %s", reason)
        return None
    try:
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
    except OSError as error:
        log.error("demo store unavailable: %s", type(error).__name__)
        return None
    return DemoStore(root=root, traces=JsonlTraceSink(root / TRACES))


def demo_store() -> DemoStore | None:
    """The store, or None: the console is off, or the directory was refused or cannot be made."""
    if not staff_enabled():
        return None
    root = store_dir()
    return None if root is None else _open(root.absolute())


_audit_lock = threading.Lock()
_audit: dict[Path, AuditSink] = {}


def audit_sink() -> AuditSink:
    """The durable audit log, one sink per store for the whole process; with no store, a fresh
    in-memory sink, as before part 2. A log whose chain does not verify is refused by the sink,
    so the process then keeps its audit in memory and logs that (the console shows the store's
    state)."""
    store = demo_store()
    if store is None:
        return InMemoryAuditSink()
    with _audit_lock:
        sink = _audit.get(store.audit)
        if sink is None:
            try:
                sink = JsonlAuditSink(store.audit)
            except Exception as error:  # noqa: BLE001 - a damaged log never fails a request (L2)
                log.error("durable audit refused: %s", type(error).__name__)
                return InMemoryAuditSink()
            _audit[store.audit] = sink
        return sink


def reset() -> None:
    """Tests only: forget the opened stores, so a new DEMO_STORE_DIR takes effect."""
    _open.cache_clear()
    with _audit_lock:
        _audit.clear()


__all__ = [
    "AUDIT",
    "DEFAULT_DIR",
    "DEMO_STORE_ENV",
    "FILES",
    "HANDOFFS",
    "TRACES",
    "DemoStore",
    "audit_sink",
    "demo_store",
    "refused_reason",
    "reset",
    "store_dir",
]
