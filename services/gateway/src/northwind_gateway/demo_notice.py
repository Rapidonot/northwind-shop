"""OPS-1 part 2 (decision 0029 §8): the public-demo notice beside the chat input.

`GET /api/demo-notice` answers with the notice exactly when the chat's text is kept for the demo
staff console (`live_trace.capture_on`, the one switch for both). Otherwise it answers 200 with
`{"notice": null}`: the portal reads this on every page load, and a 404 there was a console error on
every shop page (PR #69's e2e). The off answer is the same whether the console is off or on without
a store, and it names nothing about the console. The portal shows the text it is given, before the
shopper types. Never cached, so a change of the switch shows on the next page load.
"""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from northwind_gateway.live_trace import capture_on

NOTICE_PATH = "/api/demo-notice"
NOTICE = (
    "This is a public demo. What you type here is shown on the public staff dashboard; "
    "don't enter personal information."
)

router = APIRouter()


@router.get(NOTICE_PATH, include_in_schema=False)
def demo_notice() -> JSONResponse:
    notice = NOTICE if capture_on() else None
    return JSONResponse({"notice": notice}, headers={"Cache-Control": "no-store"})
