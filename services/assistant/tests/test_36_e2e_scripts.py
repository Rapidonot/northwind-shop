"""Row #36 PR 1, item 3: the browser journey's formatted question is the scripted model's. The
journey keeps it inline (a journey imports only ./journey and ./questions.json, NFR-08's guard),
so the two are pinned equal here, as test_playwright_servers.py pins the cart journey."""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path
from types import ModuleType

import pytest

from northwind_assistant.output_check import check_text

pytestmark = pytest.mark.req("SA-01")

REPO = Path(__file__).resolve().parents[3]


def scripted_model() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "scripted_model_36", REPO / "services/assistant/e2e/scripted_model.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_journeys_formatted_message_is_the_scripted_models() -> None:
    model = scripted_model()
    journey = (REPO / "apps/portal/e2e/chat.e2e.ts").read_text(encoding="utf-8")
    found = re.search(r'^const FORMATTED = ("[^"\n]*");$', journey, re.MULTILINE)
    assert found is not None
    assert json.loads(found.group(1)) == model.FORMATTED_MESSAGE
    assert model.SCRIPTS[model.FORMATTED_MESSAGE] is model.FORMATTED


def test_the_formatted_answer_has_bold_and_a_list_and_passes_the_check() -> None:
    model = scripted_model()
    kind, chunks = model.FORMATTED[-1]
    text = "".join(chunks)
    assert kind == "text" and "**" in text and "\n- " in text and "[P0011]" in text
    assert check_text(text, seen={"P0011"}) == text
    assert model.FORMATTED[0] == model.DEFAULT[0]  # the same search, which returns P0011
