"""The conversation's earlier turns, kept by the gateway (row #36 PR 2, item 11; SA-05 partial).

The browser never sends history: the gateway keeps the last `MAX_EXCHANGES` exchanges of each
conversation in memory, and `/api/chat` passes them to the next turn, whose prompt holds them as a
labelled data block (`prompt.user_prompt`, hard rule 6). A conversation is one (session, shopper,
region): signing in or a region change starts a new one, so turns never cross identities.

Only text the shopper saw is kept: their message, and the answer as the output check left it on
screen. Never model text the check dropped, a card-refused or invalid request (refused before the
handler), a handoff turn, or a failed turn. Text holding card data is never kept, whoever asks
(hard rule 1); nothing here is logged or written to disk.

Bounded: `MAX_CONVERSATIONS` conversations, the least recently used dropped first; each forgotten
`TTL_SECONDS` after its last use; each text cut to `MAX_STORED_CHARS`. `fresh` (the user's approval,
2026-11-28) drops a conversation's turns before a request: the portal sends it when its screen holds
no earlier turn, so the assistant remembers only what the shopper can still see. Cross-session
preferences are out of scope (SA-05's other half).
"""

from __future__ import annotations

import re
import threading
import time
from collections import OrderedDict, deque
from collections.abc import Callable
from functools import lru_cache
from typing import Literal

from northwind_common.cards import contains_card_data

MAX_EXCHANGES = 3
TTL_SECONDS = 30 * 60
MAX_CONVERSATIONS = 10_000
MAX_STORED_CHARS = 2000  # as `MAX_MESSAGE_CHARS`, and the portal's handoff turn cap

ConversationKey = tuple[str, str | None, str | None]  # (session id, shopper ID, region)
# security-reviewer L3 (2026-11-29): an answer about an order is not kept as text, so a status from
# an earlier turn is never there to be repeated as current; `get_order` must be called again.
_ABOUT_AN_ORDER = re.compile(
    r"\bO\d{6}\b|\b(?:delivered|in transit|out for delivery|picked up|label (?:has been )?created|"
    r"not yet scanned|on hold|being processed|processing|shipped|dispatched|on its way|tracking|"
    r"carrier|return (?:is |has been |was )?requested|requested a return|needs? (?:a )?review)\b",
    re.IGNORECASE,
)
NOT_KEPT_ORDER_ANSWER = "(An answer about an order. Its status may have changed: check it again.)"
Role = Literal["shopper", "assistant"]


class ConversationStore:
    def __init__(
        self,
        *,
        max_conversations: int = MAX_CONVERSATIONS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._max = max_conversations
        self._clock = clock
        self._lock = threading.Lock()
        self._items: OrderedDict[ConversationKey, tuple[float, deque[tuple[str, str]]]] = (
            OrderedDict()
        )

    def earlier(self, key: ConversationKey) -> tuple[tuple[Role, str], ...]:
        """The kept exchanges, oldest first, as (role, text) turns; () if none or expired."""
        with self._lock:
            found = self._live(key)
            if found is None:
                return ()
            self._items[key] = (self._clock(), found)
            self._items.move_to_end(key)
            out: list[tuple[Role, str]] = []
            for question, answer in found:
                out += [("shopper", question), ("assistant", answer)]
            return tuple(out)

    def checked_earlier(
        self, key: ConversationKey, message: str
    ) -> tuple[tuple[Role, str], ...] | None:
        """The scoped re-review R2: one snapshot, under the lock, both checked and returned. None,
        and the conversation forgotten, when its shopper messages and `message` hold a card."""
        with self._lock:
            found = self._live(key)
            kept = [question for question, _ in found] if found else []
            if contains_card_data("\n".join([*kept, message])):
                self._items.pop(key, None)
                return None
            if found is None:
                return ()
            self._items[key] = (self._clock(), found)
            self._items.move_to_end(key)
            out: list[tuple[Role, str]] = []
            for question, answer in found:
                out += [("shopper", question), ("assistant", answer)]
            return tuple(out)

    def completes_a_card(self, key: ConversationKey, message: str) -> bool:
        """security-reviewer M2 (2026-11-29): the kept shopper messages and `message`, joined as
        `holds_card_data` joins, hold card data (a card split across messages)."""
        with self._lock:
            found = self._live(key)
            kept = [question for question, _ in found] if found else []
        return contains_card_data("\n".join([*kept, message]))

    def add(self, key: ConversationKey, question: str, answer: str) -> None:
        if contains_card_data(question) or contains_card_data(answer):
            return  # hard rule 1: never kept, whoever asks
        if self.completes_a_card(key, question):
            self.drop(key)  # hard rule 1: the halves are forgotten too
            return
        if _ABOUT_AN_ORDER.search(answer):
            answer = NOT_KEPT_ORDER_ANSWER
        with self._lock:
            found = self._live(key) or deque(maxlen=MAX_EXCHANGES)
            found.append((question[:MAX_STORED_CHARS], answer[:MAX_STORED_CHARS]))
            self._items[key] = (self._clock(), found)
            self._items.move_to_end(key)
            while len(self._items) > self._max:
                self._items.popitem(last=False)

    def drop(self, key: ConversationKey) -> None:
        with self._lock:
            self._items.pop(key, None)

    def _live(self, key: ConversationKey) -> deque[tuple[str, str]] | None:
        item = self._items.get(key)
        if item is None:
            return None
        used, found = item
        if self._clock() - used > TTL_SECONDS:
            del self._items[key]
            return None
        return found


@lru_cache(maxsize=1)
def conversation_store() -> ConversationStore:
    """One store per gateway process (a dependency, so tests can give their own)."""
    return ConversationStore()
