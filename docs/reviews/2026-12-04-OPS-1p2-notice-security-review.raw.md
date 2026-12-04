# security-reviewer, raw report: `/api/demo-notice` off answer 404 → 200 `{"notice": null}` (row #35, PR #69)

Scoped review of the uncommitted change on HEAD `aa46ca2`, diff `$TMPDIR/ops1p2-notice-fix.diff`, 2026-12-04.
Verbatim below.

---

Security review: OPS-1 part 2, `/api/demo-notice` off answer changed from 404 to 200 `{"notice": null}` (row #35)

**Verdict: pass.** Nothing at medium or above. The 200 `{"notice": null}` leaks nothing that the old 404 hid. Two low or informational notes are below.

Diff reviewed: /private/tmp/claude-503/ops1p2-notice-fix.diff (first line "working tree vs HEAD aa46ca23413db90128d5e52a215bafbbe552a598 (uncommitted, 2026-12-04)"). This is the same file as the coordinator's /tmp/claude-503/ops1p2-notice-fix.diff. I also read the changed files in full: demo_notice.py, demoNotice.ts and the two gateway test files. For context I read live_trace.capture_on, demo_store.demo_store/_open, staff/routes.py (StaffGate, guard), app.py, Chat.tsx:433-437 and staff/staff.tw.test.tsx:232-264. I ran nothing.

## Findings

**L1 (low, review hygiene, not a security defect): the diff file is not byte-exact with the working tree.**
- At services/gateway/tests/test_ops1p2_live.py:111-113 the docstring is reflowed and reworded. The working tree says "Not cached, so a switch shows on the next load." The diff (lines 132-134) says "...so turning the console on shows the notice on the next load."
- The code and assertions are identical, so this does not change the verdict.
- How it fails: a reviewer who compares the diff against the commit would see a mismatch. Regenerate the diff, or use `make review-diff` after committing, before advisor-reviewer reads it.

**I1 (informational, test strength): the refused-directory test pins only the body.**
- services/gateway/tests/test_ops1p2_tw_store.py:140 checks only `.json() == {"notice": None}`, not the 200 status or `Cache-Control: no-store`.
- The other two off states (flag unset or garbage, and flag on with no store) pin all three in test_ops1p2_live.py:122-123 and test_ops1p2_tw_store.py:174.
- The code path is the same constant in every state (demo_notice.py:29-30), so nothing differs today. Only the pin is weaker. Optional fix: tighten it by adding the status and header asserts. This adds checks and loosens nothing.

## The four questions

**1. The off answer reveals nothing, and it is the same in every off state.**
- demo_notice.py:29-30 builds its answer only from `capture_on()`. That is `demo_store() is not None` (live_trace.py:93-95). The off body is the literal `{"notice": null}` with the literal `Cache-Control: no-store` header.
- It carries no flag value, path, refusal reason or store state. The off states are flag unset, flag set to garbage (`""`, `0`, `true`, `yes`, `" 1"`, `"1 "`; staff/flag.py:12 needs exactly `"1"`), flag on with no DEMO_STORE_DIR, flag on with a refused directory, and flag on with a directory that cannot be made (demo_store.py:105-111). All of them produce the same constant body and header.
- With the flag off, `demo_store()` returns before it reads DEMO_STORE_DIR or touches the filesystem (demo_store.py:117-118). The route therefore writes nothing and creates nothing (pinned at tw_store:177 and tw_store:143).
- The refusal log line at demo_store.py:105 already existed. It logs a fixed reason string, not the path, and it goes to the server log, never into the response.

**2. The staff routes still 404 when off, and nothing else in the gateway changed.**
- StaffGate (staff/routes.py:186-205) and `guard` (routes.py:93-96) are untouched. `/api/staff/*` is still the unknown-path 404 under every method when off, pinned at test_ops1p2_tw_store.py:175-176 over all 7 flag values.
- The diff touches no other gateway file: app.py, middleware and the chat path are unchanged.
- One thing to know, which already existed and is by design: with the flag on but the store refused, the staff routes answer (stream 409, traces `available: false`, tw_store:141-142). That state is "console on", so the console's existence is meant to be visible there. The notice route does not add to it.

**3. Hard rules 3, 4 and 7, input, writes and method**
- The response has no secret, path, environment value or internal-only content. The only string it can return is the public NOTICE text (demo_notice.py:19-22), and only when capture is on.
- The handler takes no parameters, so it reads no query, body, header or cookie. It writes nothing.
- It is declared with `@router.get` only. `include_in_schema=False` is unchanged.

**4. The portal treats every non-notice answer as no notice, and shows the notice as text only.**
- demoNotice.ts:22-33 handles each case:
  - non-ok status (a 404 from an older gateway, or any error): sets null
  - fetch rejects or the JSON does not parse: the catch sets null
  - `notice` is null, not a string, or whitespace only: sets null
  - a JSON `null` body: `body.notice` throws, the catch sets null
- Tests cover it: chatNotice.test.tsx has the new null case and keeps the 404 case. staff.tw.test.tsx:243-249 covers `null`, a number, an object, an array and a string. staff.tw.test.tsx:252-264 shows a notice is withdrawn on a later 404.
- Rendering is the React text child `{demoNotice}` (Chat.tsx:433-437), with no `dangerouslySetInnerHTML`. Markup is shown as characters (pinned at staff.tw.test.tsx:233-241).

## The trade-off

- What changed: an unknown caller can now see that this build has a demo-notice route, and that capture is not on.
- The 404 did not really hide either of those:
  - The path is a constant in the shipped portal bundle (demoNotice.ts:8). Every visitor's browser requests it on every page load (main.tsx:11).
  - The route was always registered (app.py:80). With the flag off, a non-GET method on it probably answered 405 with `Allow: GET` rather than the unknown-path 404, so the route was distinguishable before too. This is unconfirmed: I reasoned it from how Starlette/FastAPI route a matched path with the wrong method, and did not run it.
  - "Capture is not on" was already visible as 404 versus 200.
- What is newly visible is only that the feature exists, which is not sensitive. Whether the console is on, whether a store is set or refused, and any path stay hidden behind the unchanged StaffGate.
- Severity of the trade-off: none, informational.

## Checked, no findings
- Hard rules 1, 2, 5, 6, 8, 9, 10, 11: not applicable (no input, no tools, no agent scoping, no state change, chat disclosure untouched). No instruction-like text found in the diff, fixtures or log excerpt.
- Hard rules 3, 4, 7: checked; the response holds only the fixed public notice text or null; no environment value, path or secret; staff routes stay gated.
- Decision 0001 checks: not applicable (no Makefile, workflow, proxy, ledger, cassette or scanner change).
- Control surface: the diff changes no control-surface path. The e2e test and its console check are untouched.
