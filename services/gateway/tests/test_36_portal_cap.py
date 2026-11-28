"""Row #36, item 20 (the scoped advisor pass on the look fixes, finding 4): the portal batches an
`ids` lookup to fit the gateway's query cap, so its copy of the cap must equal the gateway's.
Lowering one without the other would bring the 422 back."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from northwind_gateway.shop import MAX_QUERY_CHARS

pytestmark = pytest.mark.req("SA-01")

SHOP_API = Path(__file__).resolve().parents[3] / "apps/portal/src/shopApi.ts"


def test_the_portals_query_cap_is_the_gateways() -> None:
    found = re.search(
        r"^export const MAX_QUERY_CHARS = (\d+);$", SHOP_API.read_text(), re.MULTILINE
    )
    assert found is not None, "shopApi.ts must export MAX_QUERY_CHARS"
    assert int(found.group(1)) == MAX_QUERY_CHARS
