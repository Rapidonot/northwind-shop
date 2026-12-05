"""The orders Pay (demo) placed, for the order history (SA-01 PR 2; decision 0027).

Demo orders are kept apart from the seeded store behind mcp-orders: the assistant's `get_order`
does not see them (a known limit, decision 0027). Each is held by the shopper it belongs to, with
the allow-listed fields of `list_orders` only: no token, address, amount moved or escalation reason.
`checkout.py` records them; `orders.py` reads them. Neither this module nor `orders.py` can place,
pay or confirm anything.

H-1 (decision 0030): on the hosted demo every visitor signs in as the same synthetic shopper, so
with `HOSTED=1` an order is held by (shopper, session): a visitor sees only the orders their own
session placed. With it off, the session is ignored and nothing changes. The console (`everyone`)
gets the shopper only, never a session id.
"""

from __future__ import annotations

import copy
import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from functools import cache
from typing import Any

from northwind_gateway.session import hosted_on

# The same plain words as mcp-orders' `STATUS_WORDING` for the two statuses a demo order can have
# (pinned equal by `test_sa01_pr2_orders.py`).
STATUS_TEXT: Mapping[str, str] = {"confirmed": "not yet with the carrier", "on_hold": "on hold"}


def _owner(shopper: str, session: str | None) -> tuple[str, str | None]:
    """Hosted: the shopper and the session; otherwise the shopper alone (as before H-1)."""
    return (shopper, session if hosted_on() else None)


@dataclass
class DemoOrders:
    _by_shopper: dict[tuple[str, str | None], list[dict[str, Any]]] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def record(
        self,
        *,
        shopper: str,
        session: str | None = None,
        order_id: str,
        placed_on: str,
        status: str,
        lines: Sequence[Mapping[str, Any]],
        total: Mapping[str, str],
    ) -> None:
        if status not in STATUS_TEXT:
            raise ValueError("a demo order is confirmed or on hold")
        entry = {
            "order_id": order_id,
            "placed_on": placed_on,
            "status": status,
            "status_text": STATUS_TEXT[status],
            "lines": [
                {
                    "product_id": str(line["product_id"]),
                    "variant_id": str(line["variant_id"]),
                    "quantity": int(line["quantity"]),
                }
                for line in lines
            ],
            "total": {"amount": str(total["amount"]), "currency": str(total["currency"])},
            "demo": True,
        }
        with self._lock:
            self._by_shopper.setdefault(_owner(shopper, session), []).append(entry)

    def everyone(self) -> list[tuple[str, dict[str, Any]]]:
        """OPS-1: every shopper's demo orders, as (shopper, copy of the entry), for the read-only
        demo staff console. Deep copies (lines and total too), so a reader cannot change the
        history."""
        with self._lock:
            return [
                (shopper, copy.deepcopy(entry))
                for (shopper, _session), entries in self._by_shopper.items()
                for entry in entries
            ]

    def of(self, shopper: str, session: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(entry) for entry in self._by_shopper.get(_owner(shopper, session), [])]


@cache
def demo_orders() -> DemoOrders:
    """One store for the process, as the checkout desk is one."""
    return DemoOrders()
