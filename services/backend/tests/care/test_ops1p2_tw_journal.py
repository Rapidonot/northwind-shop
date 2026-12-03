"""OPS-1 part 2, adversarial (test-writer): the handoff queue's journal after a crash or damage
(decision 0029 §3, criterion P2: "handoffs survive a restart", SA-06 N10).

Beyond the author's tests:
- a write cut short by a crash leaves a last line with no newline; the next handoff must not be
  glued onto it and lost at the following restart;
- a damaged line in the middle must not change the references the other shoppers were given;
- every reference of one process is the same after any number of restarts;
- an idempotency key reused for another shopper after a restart is a conflict, as before.

Deterministic fakes; no model.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from northwind_backend.errors import Ok
from northwind_backend.fakes.handoffs import HandoffState, JournalledHandoffQueue
from northwind_backend.handoff import Identity

pytestmark = pytest.mark.req("OPS-1")


def session(n: int) -> Identity:
    letters = "abcdefghijklmnop"
    return Identity("session", (letters[n % 16] + letters[(n // 16) % 16]) * 16, "US")


def _queue(path: Path) -> tuple[JournalledHandoffQueue, HandoffState]:
    state = HandoffState()
    return JournalledHandoffQueue(state=state, path=path), state


def _open(queue: JournalledHandoffQueue, key: str, who: Identity) -> str:
    done = queue.open_handoff(idempotency_key=key * 24, identity=who)
    assert isinstance(done, Ok), done
    return done.value


def test_references_are_the_same_after_every_restart(tmp_path: Path) -> None:
    path = tmp_path / "handoffs.jsonl"
    given: dict[int, str] = {}
    for round_ in range(3):
        queue, state = _queue(path)
        assert {ref: i for ref, i in state.opened.items()} == {
            ref: session(n) for n, ref in given.items()
        }
        n = round_ + 1
        given[n] = _open(queue, chr(ord("a") + n), session(n))
    assert list(given.values()) == ["H000001", "H000002", "H000003"]


def test_a_write_cut_short_by_a_crash_does_not_swallow_the_next_handoff(tmp_path: Path) -> None:
    path = tmp_path / "handoffs.jsonl"
    queue, _ = _queue(path)
    first = _open(queue, "a", session(1))
    with path.open("ab") as handle:  # the process died half way through the next line
        handle.write(b'{"op": "open_handoff", "key": "bbbbbbbbbbbbbbbbbbbbbbbb", "ide')
    restarted, _ = _queue(path)
    second = _open(restarted, "c", session(3))  # a shopper is told this reference
    final, state = _queue(path)
    assert state.opened.get(second) == session(3), (
        "the handoff the shopper was given a reference for is gone after the next restart"
    )
    assert state.opened.get(first) == session(1)


def test_a_damaged_line_in_the_middle_does_not_renumber_the_others(tmp_path: Path) -> None:
    path = tmp_path / "handoffs.jsonl"
    queue, _ = _queue(path)
    refs = {n: _open(queue, chr(ord("a") + n), session(n)) for n in (1, 2, 3)}
    lines = path.read_text("utf-8").splitlines()
    lines[1] = lines[1][: len(lines[1]) // 2]  # the second shopper's line is cut
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    _, state = _queue(path)
    assert state.opened.get(refs[1]) == session(1)
    assert state.opened.get(refs[3]) == session(3), (
        f"shopper 3 was told {refs[3]}; after the restart it names "
        f"{[r for r, i in state.opened.items() if i == session(3)]}"
    )


def test_a_key_reused_for_another_shopper_after_a_restart_is_still_a_conflict(
    tmp_path: Path,
) -> None:
    path = tmp_path / "handoffs.jsonl"
    queue, _ = _queue(path)
    _open(queue, "a", session(1))
    again, state = _queue(path)
    clash = again.open_handoff(idempotency_key="a" * 24, identity=session(2))
    assert not isinstance(clash, Ok)
    assert len(state.opened) == 1
    lines = [json.loads(x) for x in path.read_text("utf-8").splitlines()]
    assert len(lines) == 1
