"""OPS-1 part 2 (decision 0029 §3): the handoff queue outlives a restart.

`JournalledHandoffQueue` replays its journal through the queue's own calls, so a reference, its
case and its idempotency key come back as they were; a repeat after the restart gets the same
reference, and only real state changes are journalled. A desk told the restored references
(`remember`) answers a returning shopper with their reference without counting it toward its
open cap. On the deterministic fakes and a scripted model, so no spend.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from northwind_backend.audit import AuditContext
from northwind_backend.errors import Ok
from northwind_backend.fakes.handoffs import HandoffState, JournalledHandoffQueue
from northwind_backend.handoff import (
    DESK_FULL,
    HandoffDesk,
    HandoffRequest,
)
from northwind_common.llm import agent_runtime
from northwind_llm_replay.scripted import ScriptedLLM

from ._driver import POLICY, World, fixed_clock
from .test_sa06_handoff import CART, SESSION, script_summary, session

pytestmark = pytest.mark.req("OPS-1")


def _queue(path: Path) -> tuple[JournalledHandoffQueue, HandoffState]:
    state = HandoffState()
    return JournalledHandoffQueue(state=state, path=path), state


def _desk(queue: JournalledHandoffQueue, llm: ScriptedLLM, root: Path, **caps: int) -> HandoffDesk:
    world = World.make()
    audit = AuditContext(world.sink, correlation_id="gateway", actor="test", clock=fixed_clock)
    return HandoffDesk(
        queue=queue,
        care=world.ports(),
        audit=audit,
        runtime=lambda: agent_runtime(base_url=llm.url, root=root),
        policy=POLICY,
        **caps,
    )


def _go(desk: HandoffDesk, *requests: HandoffRequest) -> list[Any]:
    async def main() -> list[Any]:
        receipts = [await desk.request(r) for r in requests]
        await desk.settle()
        return receipts

    return asyncio.run(main())


def _lines(path: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def test_a_handoff_and_its_case_survive_a_restart(tmp_path: Path) -> None:
    journal = tmp_path / "handoffs.jsonl"
    with ScriptedLLM() as llm:
        script_summary(llm)
        queue, state = _queue(journal)
        [receipt] = _go(
            _desk(queue, llm, tmp_path / "rt"), HandoffRequest(SESSION, "button", (), CART)
        )
    assert isinstance(receipt, Ok)
    reference = receipt.value.reference
    case = state.cases[reference]

    again, restored = _queue(journal)
    assert again.skipped == 0
    assert restored.opened == {reference: SESSION}
    assert restored.cases[reference].to_dict() == case.to_dict()
    assert journal.stat().st_mode & 0o777 == 0o600


def test_a_repeat_after_the_restart_gets_the_same_reference_and_journals_nothing(
    tmp_path: Path,
) -> None:
    journal = tmp_path / "handoffs.jsonl"
    first, _ = _queue(journal)
    opened = first.open_handoff(idempotency_key="k1", identity=SESSION)
    assert isinstance(opened, Ok)
    before = _lines(journal)

    second, state = _queue(journal)
    repeat = second.open_handoff(idempotency_key="k1", identity=SESSION)
    assert repeat == opened
    assert _lines(journal) == before  # an idempotent repeat changes nothing
    fresh = second.open_handoff(idempotency_key="k2", identity=session(7))
    assert isinstance(fresh, Ok) and fresh.value != opened.value
    assert len(state.opened) == 2 and len(_lines(journal)) == 2


def test_a_dry_run_and_a_refusal_are_not_journalled(tmp_path: Path) -> None:
    other, other_state = _queue(tmp_path / "other.jsonl")
    with ScriptedLLM() as llm:
        script_summary(llm)
        _go(_desk(other, llm, tmp_path / "rt"), HandoffRequest(SESSION, "button", (), CART))
    [case] = other_state.cases.values()

    journal = tmp_path / "handoffs.jsonl"
    queue, _ = _queue(journal)
    assert isinstance(queue.open_handoff(idempotency_key="k1", identity=SESSION, dry_run=True), Ok)
    refused = queue.file_case(
        idempotency_key="k2", case=case
    )  # a reference this queue never opened
    assert not isinstance(refused, Ok)
    assert not journal.exists()


def test_a_damaged_line_is_skipped_and_counted_and_the_rest_replays(tmp_path: Path) -> None:
    journal = tmp_path / "handoffs.jsonl"
    queue, _ = _queue(journal)
    queue.open_handoff(idempotency_key="k1", identity=SESSION)
    with journal.open("a", encoding="utf-8") as handle:
        handle.write('{"op": "open_handoff", "key": "k2"}\n')  # no identity
        handle.write("not json\n")
        handle.write('{"op": "delete_everything", "key": "k3"}\n')
    queue.open_handoff(idempotency_key="k4", identity=session(9))

    again, state = _queue(journal)
    assert again.skipped == 3
    assert set(state.opened.values()) == {SESSION, session(9)}


def test_a_restored_reference_answers_its_shopper_without_taking_an_open_slot(
    tmp_path: Path,
) -> None:
    journal = tmp_path / "handoffs.jsonl"
    with ScriptedLLM() as llm:
        queue, _ = _queue(journal)
        [old] = _go(
            _desk(queue, llm, tmp_path / "rt1", max_open=1, max_runs=0),
            HandoffRequest(session(1), "button", ()),
        )
        assert isinstance(old, Ok)

        queue, state = _queue(journal)  # the restart
        desk = _desk(queue, llm, tmp_path / "rt2", max_open=1, max_runs=0)
        desk.remember(state.opened)
        back, new, third = _go(
            desk,
            HandoffRequest(session(1), "button", ()),
            HandoffRequest(session(2), "button", ()),
            HandoffRequest(session(3), "button", ()),
        )
    assert isinstance(back, Ok) and back.value.reference == old.value.reference
    assert isinstance(new, Ok) and new.value.reference != old.value.reference
    assert third == DESK_FULL  # the cap still holds for this process's own handoffs
