"""OPS-1 part 2 (decision 0029 §8): the public-demo notice beside the chat input.

`GET /api/demo-notice` answers with the notice exactly when the chat's text is kept for the demo
staff console (`live_trace.capture_on`, the one switch for both). Otherwise it is the same 404 as a
path that does not exist, so nothing hints at the console when it is off. The portal shows the text
it is given, before the shopper types.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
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
    if not capture_on():
        raise HTTPException(status_code=404, detail="Not Found")
    return JSONResponse({"notice": NOTICE}, headers={"Cache-Control": "no-store"})
