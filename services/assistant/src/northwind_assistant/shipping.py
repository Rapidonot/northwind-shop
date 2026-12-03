"""Row #36 PR 2, item 26 (plan, the user's decision 2026-11-28): each region's free-shipping
threshold, read from code (`data/fixtures/regions.json`), never from the index.

The system prompt states the caller's region's threshold, and the output check lets exactly that
figure through in a free-shipping sentence for that region (hard rule 2 is unchanged: no index
chunk holds it, and the ingest scanner is untouched).
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from decimal import Decimal
from functools import cache
from pathlib import Path

REGIONS = Path(__file__).resolve().parents[4] / "data" / "fixtures" / "regions.json"
SYMBOL = {"USD": "$", "CAD": "CA$", "GBP": "£", "EUR": "€"}


@cache
def free_shipping() -> Mapping[str, tuple[Decimal, str]]:
    """Region code -> (threshold, currency code)."""
    rows = json.loads(REGIONS.read_text(encoding="utf-8"))
    return {row["code"]: (Decimal(row["free_shipping_threshold"]), row["currency"]) for row in rows}


def threshold_text(region: str) -> str:
    """The threshold as the prompt states it: "$75", "CA$99", "£60", "€70"."""
    amount, currency = free_shipping()[region]
    figure = f"{amount:.2f}".removesuffix(".00")
    return f"{SYMBOL[currency]}{figure}"
