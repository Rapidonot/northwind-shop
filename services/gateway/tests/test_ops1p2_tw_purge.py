"""OPS-1 part 2, adversarial (test-writer): `make demo-purge` (decision 0029 §9, criterion P9).

Beyond the author's tests: a symlinked store directory into `~/.northwind` is refused, an
answer that only looks like `purge` deletes nothing, a closed or empty input deletes nothing,
a store file that is a symlink loses only the link, and a name that is a directory is left alone.
DEMO_STORE_DIR is always under `tmp_path`; nothing is ever pointed at the real store.
"""

from __future__ import annotations

import io
from pathlib import Path

import pytest

from northwind_gateway import demo_purge, demo_store

pytestmark = pytest.mark.req("OPS-1")


def _run(answer: str, tty: bool = True) -> tuple[int, str]:
    out = io.StringIO()
    code = demo_purge.main(stdin=io.StringIO(answer), stdout=out, is_tty=lambda: tty)
    return code, out.getvalue()


@pytest.fixture
def full(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "store"
    root.mkdir()
    for name in demo_store.FILES:
        (root / name).write_text('{"a": 1}\n', encoding="utf-8")
    monkeypatch.setenv(demo_store.DEMO_STORE_ENV, str(root))
    return root


@pytest.mark.parametrize(
    "answer",
    [
        "purge now\n",
        "pur\n",
        "purge;\n",
        "Purge\n",
        "purge​\n",  # a zero-width space
        "pürge\n",
        "no\npurge\n",  # only the first line is the answer
        "",  # input closed: no answer at all
        "\n",
    ],
    ids=[
        "suffix",
        "prefix",
        "punct",
        "case",
        "zero-width",
        "umlaut",
        "second-line",
        "eof",
        "blank",
    ],
)
def test_an_answer_that_is_not_exactly_purge_deletes_nothing(full: Path, answer: str) -> None:
    code, _ = _run(answer)
    assert code != 0
    assert all((full / name).exists() for name in demo_store.FILES)


def test_without_a_terminal_it_refuses_whatever_the_input_says(full: Path) -> None:
    for answer in ("purge\n", "purge", "purge\npurge\n"):
        code, out = _run(answer, tty=False)
        assert code == 2 and "needs a terminal" in out
    assert all((full / name).exists() for name in demo_store.FILES)


def test_a_symlinked_store_directory_into_the_northwind_directory_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    link = tmp_path / "innocent"
    link.symlink_to(Path("~/.northwind").expanduser())
    monkeypatch.setenv(demo_store.DEMO_STORE_ENV, str(link))
    code, out = _run("purge\n")
    assert code == 2 and "under ~/.northwind" in out


def test_a_store_file_that_is_a_symlink_loses_only_the_link(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "store"
    root.mkdir()
    outside = tmp_path / "precious.txt"
    outside.write_text("keep me\n", encoding="utf-8")
    (root / demo_store.TRACES).symlink_to(outside)
    monkeypatch.setenv(demo_store.DEMO_STORE_ENV, str(root))
    code, _ = _run("purge\n")
    assert code == 0
    assert outside.read_text(encoding="utf-8") == "keep me\n"
    assert not (root / demo_store.TRACES).exists() and not (root / demo_store.TRACES).is_symlink()


def test_a_directory_named_like_a_store_file_is_left_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "store"
    (root / demo_store.TRACES).mkdir(parents=True)
    (root / demo_store.TRACES / "inner.txt").write_text("x", encoding="utf-8")
    monkeypatch.setenv(demo_store.DEMO_STORE_ENV, str(root))
    code, out = _run("purge\n")
    assert code == 0 and "already empty" in out
    assert (root / demo_store.TRACES / "inner.txt").exists()


def test_the_counts_it_prints_are_the_lines_it_deletes(full: Path) -> None:
    (full / demo_store.TRACES).write_text('{"a": 1}\n\n{"a": 2}\n{"a": 3}', encoding="utf-8")
    _, out = _run("no\n")
    assert f"{demo_store.TRACES}: 3 lines" in out


def test_a_purge_leaves_a_directory_the_gateway_can_start_on_again(
    full: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from northwind_gateway.staff.flag import DEMO_STAFF_ENV

    assert _run("purge\n")[0] == 0
    monkeypatch.setenv(DEMO_STAFF_ENV, "1")
    demo_store.reset()
    try:
        store = demo_store.demo_store()
        assert store is not None and store.root == full.absolute()
        assert list(demo_store.audit_sink().read_all()) == []
    finally:
        demo_store.reset()
