"""OPS-1 part 2, adversarial (test-writer): where the demo store may live, when it writes, what a
card-refused request leaves behind, and what a model is sent (decision 0029 §1, §3, §8; hard rules
1, 3 and 4).

Probes beyond the author's tests:
- the store directory refused through `..` traversal, a symlink and a different-case spelling of
  `~/.northwind` (the macOS file system is case-insensitive), and when `.git` is a file (a
  worktree), without ever creating anything under `~/.northwind`;
- nothing written to the store directory with the console off, for every value but "1";
- a request refused for card data leaves no card digits, no text and no trace of it in any file of
  the store, on `/api/chat` and `/api/handoff`, in every form the card check knows;
- the stored trace's ID, and the notice text, are in nothing a model or the retrieval tool is sent.

DEMO_STORE_DIR is always under `tmp_path`.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from northwind_assistant.caller import Caller
from northwind_assistant.rag_client import RagEndpoint
from northwind_assistant.tools import ALLOWED_TOOL
from northwind_common import mcp_token
from northwind_common.llm import agent_runtime
from northwind_gateway import demo_store
from northwind_gateway.app import app
from northwind_gateway.chat import ChatServices, chat_services
from northwind_gateway.demo_notice import NOTICE
from northwind_gateway.handoff import cart_reader, handoff_desk
from northwind_gateway.settings import shopper_caller
from northwind_gateway.staff.flag import DEMO_STAFF_ENV
from northwind_llm_replay.scripted import ScriptedLLM
from northwind_mcp_catalog import testing as catalog_testing
from northwind_mcp_rag.testing import KEY, serve_retriever
from northwind_rag.retrieval import RetrievedChunk

pytestmark = pytest.mark.req("OPS-1")

SOURCE = RetrievedChunk("c1", "document", "FAQ-001", "faq", "Wash cold.")
SESSION = "0123456789abcdef0123456789abcdef"
FULLWIDTH = "".join(chr(0xFF10 + int(c)) for c in "4242424242424242")
CARD_MESSAGES = [
    "my card is 4242424242424242",
    "my card is 4242 4242 4242 4242",
    "my card is 4242-4242-4242-4242",
    f"my card is {FULLWIDTH}",
    "card: 4242 then 4242 then 4242 then 4242",
]


class Retriever:
    def __init__(self) -> None:
        self.queries: list[str] = []

    def search(self, query: str, caller: Caller) -> Sequence[RetrievedChunk]:
        self.queries.append(query)
        return [SOURCE]


@pytest.fixture
def store_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    root = tmp_path / "store"
    monkeypatch.setenv(DEMO_STAFF_ENV, "1")
    monkeypatch.setenv(demo_store.DEMO_STORE_ENV, str(root))
    demo_store.reset()
    yield root
    demo_store.reset()


@pytest.fixture
def chat_llm(tmp_path: Path) -> Iterator[tuple[ScriptedLLM, TestClient, Retriever]]:
    retriever = Retriever()
    with ScriptedLLM() as llm, serve_retriever(retriever, Caller) as (url, _):
        services = ChatServices(
            RagEndpoint(url, KEY), agent_runtime(base_url=llm.url, root=tmp_path / "rt")
        )
        app.dependency_overrides[chat_services] = lambda: services
        try:
            yield llm, TestClient(app), retriever
        finally:
            app.dependency_overrides.clear()


def _all_text(root: Path) -> str:
    return "\n".join(p.read_text("utf-8") for p in sorted(root.rglob("*")) if p.is_file())


# --- where the store may live ---


def test_dot_dot_traversal_into_the_northwind_directory_is_refused() -> None:
    sneaky = Path("~/.northwind/../.northwind/demo").expanduser()
    assert demo_store.refused_reason(sneaky) == "under ~/.northwind"
    home = Path("~").expanduser()
    assert demo_store.refused_reason(home / "x" / ".." / ".northwind") == "under ~/.northwind"


def test_a_symlink_into_the_northwind_directory_is_refused(tmp_path: Path) -> None:
    link = tmp_path / "innocent"
    link.symlink_to(Path("~/.northwind").expanduser())
    assert demo_store.refused_reason(link) == "under ~/.northwind"
    assert demo_store.refused_reason(link / "store") == "under ~/.northwind"


@pytest.mark.skipif(
    not (Path("~/.northwind").expanduser().exists() and Path("~/.NORTHWIND").expanduser().exists()),
    reason="needs ~/.northwind on a case-insensitive file system (the default on macOS)",
)
def test_a_different_case_spelling_of_the_northwind_directory_is_refused() -> None:
    """On a case-insensitive file system `~/.NORTHWIND/x` is `~/.northwind/x`."""
    other = Path("~/.NORTHWIND/demo").expanduser()
    assert demo_store.refused_reason(other) == "under ~/.northwind"


def test_a_git_file_marks_a_checkout_too(tmp_path: Path) -> None:
    """A worktree's `.git` is a file, not a directory."""
    worktree = tmp_path / "worktree"
    worktree.mkdir()
    (worktree / ".git").write_text("gitdir: /elsewhere\n", encoding="utf-8")
    assert demo_store.refused_reason(worktree / "deep" / "store") == "inside a git checkout"


def test_a_refused_directory_is_not_even_created_and_the_views_say_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checkout = tmp_path / "checkout"
    (checkout / ".git").mkdir(parents=True)
    monkeypatch.setenv(DEMO_STAFF_ENV, "1")
    monkeypatch.setenv(demo_store.DEMO_STORE_ENV, str(checkout / "a" / "b"))
    demo_store.reset()
    try:
        client = TestClient(app)
        notice = client.get("/api/demo-notice")  # no capture, so no notice
        assert notice.status_code == 200 and notice.json() == {"notice": None}
        assert notice.headers["cache-control"] == "no-store"
        assert client.get("/api/staff/stream").status_code == 409
        assert client.get("/api/staff/traces").json()["available"] is False
        assert not (checkout / "a").exists()
    finally:
        demo_store.reset()


# --- nothing is written with the console off ---


@pytest.mark.parametrize("flag", [None, "", "0", "true", "yes", " 1", "1 "])
def test_with_the_console_off_nothing_reaches_the_store_directory(
    flag: str | None,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    chat_llm: tuple[ScriptedLLM, TestClient, Retriever],
) -> None:
    llm, client, _ = chat_llm
    root = tmp_path / "store"
    if flag is None:
        monkeypatch.delenv(DEMO_STAFF_ENV, raising=False)
    else:
        monkeypatch.setenv(DEMO_STAFF_ENV, flag)
    monkeypatch.setenv(demo_store.DEMO_STORE_ENV, str(root))
    demo_store.reset()
    llm.reply_tool_use(ALLOWED_TOOL, {"query": "wash"})
    llm.reply_stream("Wash it cold [FAQ-001].")
    assert client.post("/api/chat", json={"message": "How do I wash it?"}).status_code == 200
    assert client.post("/api/chat", json={"message": "card 4242424242424242"}).status_code == 422
    assert (
        client.post("/api/chat", json={"message": "I want to talk to a person"}).status_code == 200
    )
    notice = client.get("/api/demo-notice")
    assert notice.status_code == 200 and notice.json() == {"notice": None}
    assert notice.headers["cache-control"] == "no-store"
    assert client.get("/api/staff/traces").status_code == 404
    assert client.get("/api/staff/stream").status_code == 404
    assert not root.exists(), list(tmp_path.rglob("*"))
    demo_store.reset()


# --- a card-refused request keeps nothing ---


@pytest.mark.parametrize("message", CARD_MESSAGES, ids=[f"form{i}" for i in range(5)])
def test_a_card_refused_chat_leaves_no_digits_and_no_text_in_any_store_file(
    store_on: Path, chat_llm: tuple[ScriptedLLM, TestClient, Retriever], message: str
) -> None:
    llm, client, retriever = chat_llm
    reply = client.post("/api/chat", json={"message": message})
    assert reply.status_code == 422
    assert llm.requests == [] and retriever.queries == []
    stored = _all_text(store_on)
    assert "4242" not in stored and "４２４２" not in stored
    assert "my card" not in stored and "card:" not in stored
    [view] = client.get("/api/staff/traces").json()["traces"]
    assert view["outcome"] == "refused" and view["message"] is None and view["answer"] is None
    assert view["title"] == "Message refused: card data"  # the user's live look item 5; no text
    assert view["steps"] and all(s["node"] == "shopper-chat" for s in view["steps"])


def test_a_card_refused_chat_is_not_kept_in_the_model_free_history_either(
    store_on: Path, chat_llm: tuple[ScriptedLLM, TestClient, Retriever]
) -> None:
    """After a refusal the next ordinary message still works and its trace is separate."""
    llm, client, _ = chat_llm
    client.post("/api/chat", json={"message": "my card is 4242424242424242"})
    llm.reply_tool_use(ALLOWED_TOOL, {"query": "wash"})
    llm.reply_stream("Wash it cold [FAQ-001].")
    client.post("/api/chat", json={"message": "How do I wash it?"})
    traces = client.get("/api/staff/traces").json()["traces"]
    assert sorted(t["outcome"] for t in traces) == ["ok", "refused"]
    assert "4242" not in _all_text(store_on)
    for request in llm.requests:
        assert "4242" not in json.dumps(request["body"])


@pytest.mark.parametrize("message", CARD_MESSAGES[:4], ids=[f"form{i}" for i in range(4)])
def test_a_card_refused_handoff_leaves_no_digits_and_no_text_in_any_store_file(
    store_on: Path, monkeypatch: pytest.MonkeyPatch, message: str
) -> None:
    monkeypatch.setenv(mcp_token.KEY_ENV, catalog_testing.KEY.decode())

    class Desk:
        async def request(self, *a: Any, **k: Any) -> Any:
            raise AssertionError("a refused request never reaches the desk")

        def known(self, identity: Any) -> bool:
            return False

    class NoCart:
        async def read(self, caller: Caller) -> Any:
            return None

    app.dependency_overrides[handoff_desk] = lambda: Desk()
    app.dependency_overrides[cart_reader] = lambda: NoCart()
    app.dependency_overrides[shopper_caller] = lambda: Caller(region="US", session=SESSION)
    try:
        client = TestClient(app)
        reply = client.post(
            "/api/handoff",
            json={"turns": [{"role": "shopper", "text": message}], "trigger": "button"},
        )
        assert reply.status_code == 422
        stored = _all_text(store_on)
        assert "4242" not in stored and "４２４２" not in stored and "my card" not in stored
        [view] = client.get("/api/staff/traces").json()["traces"]
        assert view["entry"] == "talk-to-person" and view["outcome"] == "refused"
        assert {g["key"]: g["state"] for g in view["guardrails"]} == {"card": "fired"}
    finally:
        app.dependency_overrides.clear()


# --- nothing of the trace is in what a model is sent ---


def test_the_stored_trace_id_and_the_notice_are_in_nothing_a_model_or_the_tool_is_sent(
    store_on: Path, chat_llm: tuple[ScriptedLLM, TestClient, Retriever]
) -> None:
    llm, client, retriever = chat_llm
    llm.reply_tool_use(ALLOWED_TOOL, {"query": "wash"})
    llm.reply_stream("Wash it cold [FAQ-001].")
    client.post("/api/chat", json={"message": "How do I wash it?"})
    ids = {
        json.loads(line)["trace"]
        for line in (store_on / demo_store.TRACES).read_text("utf-8").splitlines()
    }
    assert len(ids) == 1
    [tid] = ids
    assert llm.requests, "the scripted model saw no request"
    sent = json.dumps(llm.requests, sort_keys=True)
    assert tid not in sent
    assert "public demo" not in sent and NOTICE not in sent
    assert not any("trace" in h for r in llm.requests for h in r["headers"])
    assert all(tid not in q for q in retriever.queries)
