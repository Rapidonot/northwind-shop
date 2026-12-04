"""H-1, the user's addition 2: one real committed suggested-question request, sent through the
hosted proxy with live off, gets its recorded answer. $0: no upstream exists in this test.

The request is rebuilt from the committed `assistant-smoke` cassette for the first suggested
question (`apps/portal/e2e/questions.json`, "product", signed out). Its hash is computed with
`llm-replay`'s own functions, by import, and must equal the cassette's own hash, so the hosted
proxy's key is the replay proxy's key, not a copy of it.
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx2 as httpx
import pytest
from starlette.testclient import TestClient

import northwind_hosting.proxy as hosted
import northwind_llm_replay.scrub as replay_scrub
from northwind_common.llm import PLACEHOLDER_API_KEY
from northwind_hosting.config import HostedSettings
from northwind_hosting.ledger import HostedLedger
from northwind_hosting.proxy import HostedProxy, create_app
from northwind_llm_replay.cassette import Cassette

pytestmark = pytest.mark.req("H-1")

REPO = Path(__file__).resolve().parents[3]
SUITE = "assistant-smoke"
QUESTIONS = json.loads((REPO / "apps/portal/e2e/questions.json").read_text())


def suggested_question_cassette() -> Cassette:
    """The signed-out product question's first call, found by content, not by a pinned hash."""
    question = QUESTIONS["product"]
    found = []
    for path in sorted((REPO / "cassettes" / SUITE).glob("*.json")):
        cassette = Cassette.from_json(path.read_text())
        if (
            question in json.dumps(cassette.match["body"])
            and cassette.seq == 0
            and "signed_in" not in (cassette.test_id or "")
        ):
            found.append(cassette)
    assert len(found) == 1, "expected exactly one signed-out first call for the product question"
    return found[0]


def test_the_hosted_proxy_uses_llm_replays_own_hash_functions() -> None:
    for name in ("request_hash", "match_key", "scrub"):
        assert getattr(hosted, name) is getattr(replay_scrub, name)


def test_a_real_suggested_question_gets_its_recorded_answer_with_live_off(tmp_path: Path) -> None:
    cassette = suggested_question_cassette()
    match = cassette.match
    # The same hash by llm-replay's own functions, from the committed request.
    rebuilt = replay_scrub.match_key(
        match["method"], match["path"], match["headers"], replay_scrub.scrub(match["body"])
    )
    assert replay_scrub.request_hash(rebuilt) == cassette.hash

    (tmp_path / "store").mkdir()
    settings = HostedSettings(
        ledger_path=tmp_path / "absent-ledger.jsonl",
        store_dir=tmp_path / "store",
        cassette_root=REPO / "cassettes",
        suites=(SUITE,),
        daily_cap_usd=5.0,
        total_cap_usd=20.0,
        live_at_start=False,
        port=0,
    )
    calls: list[httpx.Request] = []

    def upstream(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(500)

    proxy = HostedProxy(
        settings,
        HostedLedger(settings.ledger_path, daily_cap_usd=5.0, total_cap_usd=20.0),
        key=lambda: None,
        transport=httpx.MockTransport(upstream),
    )
    client = TestClient(create_app(proxy))
    response = client.post(
        match["path"],
        content=json.dumps(match["body"]).encode("utf-8"),
        headers={
            **match["headers"],
            "content-type": "application/json",
            "x-api-key": PLACEHOLDER_API_KEY,
        },
    )
    assert response.status_code == cassette.status
    assert response.text == cassette.body
    assert response.headers["content-type"].startswith(cassette.content_type)
    assert calls == []
    assert not settings.ledger_path.exists()
