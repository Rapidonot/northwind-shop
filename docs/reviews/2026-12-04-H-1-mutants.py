"""Apply each mutant to a source file, run the named tests, and restore the file (always).

Usage: python mutants.py <spec.json> <log path>
spec: [{"name", "file", "old", "new", "tests": [...], "cmd"?: [...]}]
`cmd`, when given, replaces the pytest command (the portal mutants run Vitest with it); the
tests are appended to it. A mutant is CAUGHT when the test command exits non-zero with it
applied. The original is restored from memory in `finally`, and the file is compared afterwards.
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

PYTEST = ["uv", "run", "pytest", "-q", "-p", "no:randomly", "-p", "no:cacheprovider"]
spec = json.loads(Path(sys.argv[1]).read_text())
log = Path(sys.argv[2])
out: list[str] = []
failed = False
for m in spec:
    path = Path(m["file"])
    original = path.read_text()
    if original.count(m["old"]) != 1:
        found = original.count(m["old"])
        out.append(f"MUTANT {m['name']}: SPEC ERROR (old text found {found} times)")
        failed = True
        continue
    for cache in path.parent.glob("__pycache__"):
        shutil.rmtree(cache)  # a stale .pyc of an equal-size mutant must never be reused
    try:
        path.write_text(original.replace(m["old"], m["new"]))
        base = m.get("cmd") or PYTEST
        try:
            r = subprocess.run(  # noqa: S603 - argv from the committed spec
                [*base, *m["tests"]],
                capture_output=True,
                text=True,
                timeout=300,
                env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
            )
        except subprocess.TimeoutExpired:
            # A hang is not a pass: recorded as caught, and named so.
            r = subprocess.CompletedProcess(base, 124, stdout="TIMEOUT after 300 s", stderr="")
    finally:
        path.write_text(original)
    if path.read_text() != original:
        sys.exit(f"{path} was not restored")
    lines = r.stdout.splitlines()
    tail = [
        ln
        for ln in lines
        if ln.startswith(("FAILED", "ERROR")) or " passed" in ln or " failed" in ln
    ]
    tail = [ln for ln in tail if "trust settings" not in ln]
    tail = tail or [ln for ln in lines if "TIMEOUT" in ln]
    verdict = "CAUGHT" if r.returncode != 0 else "SURVIVED"
    failed |= r.returncode == 0
    out.append(f"MUTANT {m['name']}: {verdict} (exit {r.returncode})")
    out.extend(f"    {ln}" for ln in tail[-6:])
with log.open("a") as f:
    f.write("\n".join(out) + "\n")
print("\n".join(out))
sys.exit(1 if failed else 0)
