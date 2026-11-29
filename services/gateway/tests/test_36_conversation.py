"""Row #36 PR 2, item 11 (SA-05 partial, plan 2026-11-28): the gateway keeps the last 3 exchanges
of a conversation in memory, and the next turn's prompt gets them as data (hard rules 1, 6).

- Only the shopper's message and the checked answer the shopper saw are kept: never model text
  the check dropped, never a card-refused or invalid request (refused before the handler), never a
  handoff turn, and never a failed turn.
- Kept per (session, shopper, region), at most 3 exchanges, for 30 minutes, at most
  `MAX_CONVERSATIONS` conversations, the least recently used dropped first.
- `fresh: true` (the user's approval, 2026-11-28) drops the conversation's exchanges before the
  turn, and can do nothing else. The portal sends it when its screen holds no earlier turn.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from northwind_assistant.caller import Caller
from northwind_assistant.turn import Citations, Reset, TextDelta, TurnError
from northwind_common.mcp_token import KEY_ENV
from northwind_gateway import chat as chat_module
from northwind_gateway.app import app
from northwind_gateway.chat import ChatServices, chat_services
from northwind_gateway.conversation import (
    MAX_CONVERSATIONS,
    MAX_EXCHANGES,
    TTL_SECONDS,
    ConversationStore,
    conversation_store,
)
from northwind_gateway.session import COOKIE, session_key, sign
from northwind_mcp_catalog import testing as catalog_testing

pytestmark = pytest.mark.req("SA-05")

KEY = catalog_testing.KEY
CARD = "4242" * 4


# -- the store ------------------------------------------------------------------------------------


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_the_bounds_are_three_exchanges_thirty_minutes() -> None:
    assert (MAX_EXCHANGES, TTL_SECONDS) == (3, 30 * 60)
    assert MAX_CONVERSATIONS == 10_000


def test_only_the_last_three_exchanges_are_kept_oldest_first() -> None:
    store = ConversationStore()
    key = ("s1", None, "US")
    for n in range(5):
        store.add(key, f"q{n}", f"a{n}")
    assert store.earlier(key) == (
        ("shopper", "q2"),
        ("assistant", "a2"),
        ("shopper", "q3"),
        ("assistant", "a3"),
        ("shopper", "q4"),
        ("assistant", "a4"),
    )


def test_a_conversation_expires_after_thirty_minutes_idle() -> None:
    clock = Clock()
    store = ConversationStore(clock=clock)
    key = ("s1", None, "US")
    store.add(key, "q", "a")
    clock.now += TTL_SECONDS - 1
    assert store.earlier(key)
    clock.now += TTL_SECONDS + 1
    assert store.earlier(key) == ()


def test_the_least_recently_used_conversation_goes_first() -> None:
    store = ConversationStore(max_conversations=2)
    store.add(("a", None, "US"), "q", "a")
    store.add(("b", None, "US"), "q", "a")
    store.earlier(("a", None, "US"))  # a is used again
    store.add(("c", None, "US"), "q", "a")
    assert store.earlier(("b", None, "US")) == ()
    assert store.earlier(("a", None, "US")) != ()


def test_drop_forgets_only_that_conversation() -> None:
    store = ConversationStore()
    store.add(("a", None, "US"), "q", "a")
    store.add(("b", None, "US"), "q", "a")
    store.drop(("a", None, "US"))
    assert store.earlier(("a", None, "US")) == ()
    assert store.earlier(("b", None, "US")) != ()


def test_card_data_is_never_stored_even_if_a_caller_tries() -> None:
    store = ConversationStore()
    store.add(("a", None, "US"), f"my card {CARD}", "ok")
    store.add(("a", None, "US"), "fine", f"echo {CARD}")
    assert store.earlier(("a", None, "US")) == ()


def test_stored_text_is_capped() -> None:
    from northwind_gateway.conversation import MAX_STORED_CHARS

    store = ConversationStore()
    store.add(("a", None, "US"), "q" * 5000, "a" * 5000)
    [(_, question), (_, answer)] = store.earlier(("a", None, "US"))
    assert len(question) == len(answer) == MAX_STORED_CHARS


# -- through /api/chat ----------------------------------------------------------------------------


class Turns:
    """A stand-in for `stream_answer`: records what each turn was given, and answers as told."""

    def __init__(self) -> None:
        self.earlier: list[tuple[tuple[str, str], ...]] = []
        self.callers: list[Caller] = []
        self.script: list[list[Any]] = []

    async def __call__(
        self, message: str, caller: Caller, *args: Any, **kwargs: Any
    ) -> AsyncIterator[Any]:
        self.earlier.append(tuple(kwargs.get("earlier", ())))
        self.callers.append(caller)
        events = (
            self.script.pop(0)
            if self.script
            else [TextDelta(f"answer to {message}"), Citations(())]
        )
        for event in events:
            yield event


@pytest.fixture
def turns(monkeypatch: pytest.MonkeyPatch) -> Iterator[Turns]:
    monkeypatch.setenv(KEY_ENV, KEY.decode())
    monkeypatch.setenv("DEV_SHOPPER_REGION", "US")
    fake = Turns()
    monkeypatch.setattr(chat_module, "stream_answer", fake)
    store = ConversationStore()
    app.dependency_overrides[chat_services] = lambda: ChatServices(None, None)  # type: ignore[arg-type]
    app.dependency_overrides[conversation_store] = lambda: store
    try:
        yield fake
    finally:
        app.dependency_overrides.clear()


def cookie(session: str) -> dict[str, str]:
    return {"cookie": f"{COOKIE}={sign(session_key(KEY), session)}"}


def post(body: dict[str, Any], session: str = "a" * 32) -> Any:
    return TestClient(app).post("/api/chat", json=body, headers=cookie(session))


def test_a_first_message_has_no_earlier_turns_and_the_second_has_the_first(turns: Turns) -> None:
    post({"message": "Which jacket is warmest?", "fresh": True})
    post({"message": "Is it waterproof?"})
    assert turns.earlier == [
        (),
        (
            ("shopper", "Which jacket is warmest?"),
            ("assistant", "answer to Which jacket is warmest?"),
        ),
    ]


def test_the_answer_kept_is_the_checked_one_the_shopper_saw(turns: Turns) -> None:
    turns.script = [[TextDelta("dropped "), Reset(), TextDelta("shown"), Citations(())]]
    post({"message": "q1", "fresh": True})
    post({"message": "q2"})
    assert turns.earlier[1] == (("shopper", "q1"), ("assistant", "shown"))


def test_fresh_drops_the_earlier_turns(turns: Turns) -> None:
    post({"message": "q1", "fresh": True})
    post({"message": "q2", "fresh": True})
    assert turns.earlier == [(), ()]


def test_a_failed_turn_is_not_kept(turns: Turns) -> None:
    turns.script = [[TextDelta("partial"), TurnError("replay_miss")]]
    post({"message": "q1", "fresh": True})
    post({"message": "q2"})
    assert turns.earlier[1] == ()


def test_a_handoff_turn_is_not_kept_and_fresh_still_applies(turns: Turns) -> None:
    post({"message": "q1", "fresh": True})
    post({"message": "I want to talk to a real person", "fresh": True})
    post({"message": "q3"})
    assert turns.earlier == [(), ()]  # the handoff made no model turn, and q1 was dropped


def test_a_card_refused_message_is_never_kept_and_drops_nothing(turns: Turns) -> None:
    post({"message": "q1", "fresh": True})
    refused = post({"message": f"my card {CARD}", "fresh": True})
    assert refused.status_code == 422
    post({"message": "q2"})
    assert turns.earlier[1] == (("shopper", "q1"), ("assistant", "answer to q1"))


def test_an_invalid_body_drops_nothing(turns: Turns) -> None:
    post({"message": "q1", "fresh": True})
    assert post({"message": "  ", "fresh": True}).status_code == 422
    assert post({"message": "x", "fresh": "yes"}).status_code == 422
    post({"message": "q2"})
    assert turns.earlier[1] == (("shopper", "q1"), ("assistant", "answer to q1"))


def test_one_session_never_sees_anothers_turns(turns: Turns) -> None:
    post({"message": "secret question", "fresh": True}, session="a" * 32)
    post({"message": "hello"}, session="b" * 32)
    assert turns.earlier[1] == ()


def test_a_new_session_starts_a_new_conversation(turns: Turns) -> None:
    client = TestClient(app)
    client.post("/api/chat", json={"message": "q1", "fresh": True})
    client.cookies.clear()
    client.post("/api/chat", json={"message": "q2"})
    assert turns.earlier[1] == ()


def test_the_body_still_takes_only_message_and_fresh(turns: Turns) -> None:
    response = post({"message": "q", "fresh": True, "history": ["x"]})
    assert response.status_code == 422


# -- security-reviewer M2 and L3 (docs/reviews/2026-11-29-36-pr2-security-review.md) -------------


def test_m2_a_card_split_across_two_messages_is_refused_and_forgotten(turns: Turns) -> None:
    assert post({"message": "4242 4242", "fresh": True}).status_code == 200
    second = post({"message": "4242 4242"})
    assert second.status_code == 422  # the two together are a card number: never re-sent
    post({"message": "hello"})
    assert turns.earlier[-1] == ()  # and the conversation that held half of it is forgotten
    assert all("4242" not in text for turn in turns.earlier for _, text in turn)


def test_m2_the_store_never_keeps_an_exchange_that_completes_a_card() -> None:
    store = ConversationStore()
    key = ("s", None, "US")
    store.add(key, "4242 4242", "ok")
    store.add(key, "4242 4242", "ok")
    assert all("4242" not in text for _, text in store.earlier(key)[2:])
    assert (
        "".join(text for role, text in store.earlier(key) if role == "shopper").count("4242") <= 2
    )


def test_l3_an_answer_about_an_order_is_not_kept_as_text(turns: Turns) -> None:
    turns.script = [
        [TextDelta("O000418 is on hold, and a person is looking at it."), Citations(())]
    ]
    post({"message": "Where is my latest order?", "fresh": True})
    post({"message": "Is it there yet?"})
    [(_, question), (_, answer)] = turns.earlier[1]
    assert question == "Where is my latest order?"
    assert "O000418" not in answer and "on hold" not in answer


def test_r2_the_card_check_and_the_earlier_turns_are_one_snapshot() -> None:
    """The scoped re-review R2: what is checked is exactly what the turn is given."""
    store = ConversationStore()
    key = ("s", None, "US")
    assert store.checked_earlier(key, "4242 4242") == ()
    store.add(key, "4242 4242", "ok")
    assert store.checked_earlier(key, "4242 4242") is None  # the two together are a card
    assert store.earlier(key) == ()  # and the conversation is forgotten


def test_r3_every_order_status_wording_and_return_result_is_not_kept() -> None:
    from northwind_gateway.conversation import NOT_KEPT_ORDER_ANSWER
    from northwind_mcp_orders.wording import STATUS_WORDING

    for words in [*STATUS_WORDING.values(), "Your return is requested.", "It needs review."]:
        store = ConversationStore()
        store.add(("s", None, "US"), "where is it?", f"Your latest order is {words}.")
        assert store.earlier(("s", None, "US"))[1] == ("assistant", NOT_KEPT_ORDER_ANSWER), words
