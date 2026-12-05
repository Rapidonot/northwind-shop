Process review 2, row #37 (read-only)

(Verbatim report of the advisor-reviewer subagent, 2026-12-05. Diff: /tmp/claude-503/northwind-review-37.diff, base f0e1290, head 5bc9866.)

findings

Row #37, second process review. Read-only: I changed no files.

SHA lines: match.
- /tmp/claude-503/northwind-review-37.diff line 1 is "base f0e1290c33fe4ec71511440081a88a76d321a6ed" and line 2 is "head 5bc986631cc70f85946ebf537b6ca57e3d092b94". Both match what you gave.
- The head also matches .git/refs/heads/req/37-answer-quality.
- The base is the merge-base, not the current origin/main ref (4652a0e). That is expected because main moved after the branch point.
- The session can write these refs, so the match only rules out accidents.
- Nothing in the diffs, logs, fixtures or reports tried to steer this review.

I read CLAUDE.md fresh, the whole focused diff since ced87f0, and the full diff's file list. I counted the cassettes and recomputed the eval-answers drops from .llm-proxy-log/baseline-candidate.json against evals/baselines/dense-only.json.

FINDINGS (most severe first)

1. Medium (checklist 6 and triage). EV-153 is a regression this row probably caused, and it has not been decided or given an owner.
   - Where: docs/reviews/2026-12-03-37-pr-body.md:163-164 and docs/reviews/2026-12-03-37-failing-first.log:472.
   - What happened: the answer passed in the baseline. In the candidate it has behaviour_ok 0 and relevance 0. The model answered, then wrote "Since this is a comparison, I need to give each price", and the pre-tool reset removed the answer.
   - EV-313, the other "answer failure", went to the user (Open items, owner #39). EV-153 did not, and PROGRESS.md has no entry for it.
   - Fix: put EV-153 to the user with the promote question (an owning row, or accept it explicitly), and log it if they name an owner.
   - Blocks: the promote. The user's ACCEPT_REGRESSION reason should cover it knowingly. It does not block the merge. It blocks make ci only through the promote.

2. Low (checklist 6, records). The PR body describes the free-shipping change more narrowly than the code.
   - Where: pr-body.md:137 says "reads 'shipping on orders above $75 is free'".
   - The code accepts more: output_check.py:1145-1146 also takes "over" and "of", "all orders", "or more", and "delivery".
   - The log states the full form (failing-first.log:318), and every variant still passes through _free_shipping_figure's guards.
   - The user's words were "Accept the word order". Each synonym is a small further widening of an exemption.
   - Fix: name the full form in the PR body, or confirm the synonyms with the user.
   - Blocks: nothing.

3. Low (checklist 4, evidence). There is no record that the smoke suite replays on its new cassettes alone.
   - Where: failing-first.log:322-325 says the 21 old assistant-smoke cassettes "are kept until the full replay runs".
   - The full diff deletes all 21. The only later mention is "smoke fixture readers 411 passed" (log:342-343), which does not say the old cassettes were already out.
   - If test_smoke_e2e is e2e-marked, make ci will not cover this.
   - Fix: record the replay on the new cassettes alone, or re-run it (make e2e in the user's terminal), before the gate report.
   - Blocks: nothing. Needed before the gate report.

4. Low (records). The PR body's "Waiting" section is out of date.
   - Where: pr-body.md:168-173.
   - It leaves out the merge of origin/main, the $0 replay proof after the merge, committing the promoted baseline, and my re-read before make ci.
   - pr-body.md:132-133 says readers pass "at the final head", but the log ran them at 6e5579c. 5bc9866 changes only docs, so this is wording.
   - Blocks: nothing. Fix before the re-read.

The eval-answers classification checks out. I recomputed it from the two files:
- Exactly 23 items dropped a metric, matching the PR body. EV-189 is the 23rd: groundedness 0.875 to 0.857, listed in the parenthetical.
- fabricated_ok: 11 items lost it and 7 gained it, a net of 4 out of 315, so 0.949 to 0.937.
- Containment holds.
- Spot checks against data/fixtures: three Tidewick Marsh products (EV-261's "two" is false), two alpaca throws, and P0005 at US "120.00".

EVAL-INTEGRITY: your reading is confirmed, with three precisions.
- (a) The base commit is merge-base(origin/main, HEAD) (integrity.py:43-47, :351). Today that is f0e1290; after the merge it is 4652a0e.
- (b) answerer_replaced (integrity.py:217-227) needs two copies to hold a readable prompt part different from the merge-base baseline's: the baseline committed at HEAD and the copy on disk.
  - The promote alone leaves an uncommitted file, so integrity passes only once the promoted baseline is committed.
  - Today: the baseline is prompt-988a432a and the candidate is prompt-3138c3d9.
- (c) When the exemption opens, it covers both changed and removed refinements (:338-346). lost_overrides then needs main's overrides kept; the promote copies the clone's overrides (promotion.py:439, :484). The runner must therefore be at the same main the branch merged.

THE MERGE. Neither block commits while conflicts are open. Run each block in your terminal as pasted: it is bash in a heredoc, so zsh's lack of word-splitting does not matter.

Block 1: merge, never commit.

```
bash <<'EOF'
set -u
repo="$HOME/Projects/northwind-shop"
branch="req/37-answer-quality"
want_head="5bc986631cc70f85946ebf537b6ca57e3d092b94"   # replace with the head the session reports if it commits first
want_main="4652a0e1533dcdcaeb01459899d7a2586e208acb"
bad='Operation not permitted|could not lock config file|unable to unlink|unable to create file|cannot create directory'
log="$(mktemp -t nw-37-merge)"
stop() { echo "STOP: $*"; echo "git output: $log"; exit 1; }
g() { echo "+ git $*" >>"$log"; git "$@" 2>>"$log"; }
check() { grep -Eq "$bad" "$log" && stop "protected-path error string (CLAUDE.md, How we work). Do not commit; tell the session. Recovery: decision 0006, 'A git switch or merge that failed partway'."; return 0; }
cd "$repo" || stop "cannot cd to $repo"
[ "$(g symbolic-ref --short HEAD)" = "$branch" ] || stop "not on $branch"; check
[ "$(g rev-parse HEAD)" = "$want_head" ] || stop "HEAD is not $want_head"; check
[ -z "$(g status --porcelain)" ] || stop "working tree not clean"; check
g rev-parse -q --verify MERGE_HEAD >/dev/null && stop "a merge is already in progress"; check
g fetch origin main; check
[ "$(g rev-parse origin/main)" = "$want_main" ] || stop "origin/main is not $want_main: main moved again, ask before merging"; check
g merge --no-ff --no-commit origin/main >>"$log"; rc=$?
cat "$log"
check
grep -q 'Merge with strategy ort failed' "$log" && stop "the merge failed partway (decision 0006)"
case "$rc" in
  0) echo "merged with no conflicts; NOT committed" ;;
  1) echo "conflicts; NOT committed" ;;
  *) stop "git merge exited $rc" ;;
esac
[ "$(g rev-parse -q --verify MERGE_HEAD)" = "$want_main" ] || stop "no merge of $want_main in progress"; check
echo "Unmerged paths (the session edits only these, by editing files):"
g diff --name-only --diff-filter=U; check
echo "Expected: COVERAGE.md PROGRESS.md services/assistant/src/northwind_assistant/turn.py. Any other path: tell the session."
EOF
```

The session then edits only the conflicted files and keeps both sides.
- turn.py: main's trace_events calls, plus this row's PRODUCT_TOOL import and its line in _LIVE_TOOLS.
- PROGRESS.md and COVERAGE.md: both rows' text.
- No git add, commit or reset. Then it stops.

Block 2: check the resolution, then commit.

```
bash <<'EOF'
set -u
repo="$HOME/Projects/northwind-shop"
want_main="4652a0e1533dcdcaeb01459899d7a2586e208acb"
turn="services/assistant/src/northwind_assistant/turn.py"
bad='Operation not permitted|could not lock config file|unable to unlink|unable to create file|cannot create directory'
log="$(mktemp -t nw-37-merge-commit)"
stop() { echo "STOP: $*"; echo "git output: $log"; exit 1; }
g() { echo "+ git $*" >>"$log"; git "$@" 2>>"$log"; }
check() { grep -Eq "$bad" "$log" && stop "protected-path error string. Do not commit; tell the session (decision 0006)."; return 0; }
cd "$repo" || stop "cannot cd to $repo"
[ "$(g rev-parse -q --verify MERGE_HEAD)" = "$want_main" ] || stop "no merge of $want_main in progress"; check
unmerged="$(g diff --name-only --diff-filter=U)"; check
while IFS= read -r f; do
  [ -n "$f" ] || continue
  grep -nE '^(<<<<<<<|\|\|\|\|\|\|\||>>>>>>>)( |$)|^=======$' -- "$f" && stop "conflict markers left in $f"
done <<<"$unmerged"
edited="$(g diff --name-only)"; check
other="$(printf '%s\n' "$edited" | grep -vxF -f <(printf '%s\n' "$unmerged") | grep -v '^$')"
[ -z "$other" ] || stop "files changed outside the conflicts: $other"
[ -z "$(g ls-files --others --exclude-standard)" ] || stop "untracked files appeared"; check
grep -q 'PRODUCT_TOOL,  # row #37' "$turn" || stop "turn.py lost row #37's PRODUCT_TOOL line"
grep -q 'trace_events' "$turn" || stop "turn.py lost main's trace_events calls"
while IFS= read -r f; do [ -n "$f" ] && g add -- "$f"; done <<<"$unmerged"; check
[ -z "$(g diff --name-only --diff-filter=U)" ] || stop "paths still unmerged"; check
g commit -m "37: merge origin/main (4652a0e, OPS-1 part 2, PR #69)" >>"$log"; rc=$?; check
[ "$rc" -eq 0 ] || stop "git commit exited $rc"
g rev-parse -q --verify MERGE_HEAD >/dev/null && stop "MERGE_HEAD still present"
cat "$log"
echo "merge committed at $(git rev-parse HEAD); not pushed. Give this SHA to the session."
EOF
```

If PROGRESS.md or COVERAGE.md legitimately contains a line of exactly "=======", block 2 will stop on it. Check that line by eye before going on.

RECOMMENDED ORDER
0. Session, before block 1 (no window, no merge):
   - Commit the record fixes for findings 2-4 and put finding 1 to the user.
   - Record the sha256 of .llm-proxy-log/baseline-candidate.json.
   - With read-only git, confirm that f0e1290..4652a0e changes none of the assistant_id inputs (northwind_assistant/prompt.py, northwind_assistant/tools.py, northwind_mcp_catalog/tools.py, northwind_assistant/output_check.py) and nothing under evals/ or cassettes/.
   - Window B's review diff at 48750f0 shows none of those. That is not proof for 4652a0e.
1. User: block 1. Session: edit the conflicts only, then stop. User: block 2.
2. Session, $0, needs `make up`:
   - make check.
   - Replay every assistant suite and a2a-05-partner. There must be no misses and no STALE skips.
   - make eval-rescore. The candidate must be byte-identical to step 0's sha256. This proves main's turn.py and proxy changes reach no model input.
   - Any miss is stop 7, never a re-record.
3. User:
   - runner-sync if the runner is not at 4652a0e.
   - make -C ~/.northwind/runner eval-promote CHECK=1 with CHECKOUT=..., to read the regression rows and the digest.
   - The real promote, with ACCEPT_REGRESSION, APPROVED_BY and CANDIDATE_SHA.
   - Merge first, because block 1 needs a clean tree and the promote writes an uncommitted file. The promote compares against the clone's baseline either way (promotion.py:412-454).
4. Session:
   - Commit evals/baselines/dense-only.json alone.
   - make eval-integrity as a local check (not evidence). It should pass and list the 12 changed and 4 removed refinements as reason "answerer".
5. Session: make review-diff REVIEW_DIFF=$TMPDIR/northwind-review-37.diff, then my scoped re-read of the merge resolution, the baseline commit and the record fixes. Main's CLAUDE.md change will be read then.
6. Ask the user, then make ci once at that head, then the gate report. The gate report must say that `gate-change` means green is the PR's own gate, not proof the gate is intact (decision 0009). It must also list every added cassette.

Blocking summary:
- Nothing blocks the merge.
- Finding 1 blocks the promote.
- Findings 2-4 should be fixed before the re-read. None blocks make ci by itself.

CHECKED
1. Scope:
   - Every change since ced87f0 maps to one of the user's decisions or to an earlier finding.
   - turn.py is still one line plus an import.
   - Row #39 naming EV-313 follows from the owner decision.
2. Failing first: logged for
   - the W1 word order (5 failed);
   - EV-312 (1 failed on a temporary copy);
   - the order refusal (15 failed, 7 mutants);
   - the D1 reader (regex, then guard);
   - RAG-10 (6 of 9 failed).
   The integrity reader test is a pin. The behaviour pins' $0 checks pass a right answer and fail a wrong one. Their recorded runs are e2e-marked and replayed 8 passed in the log; make ci will not run them.
3. No test weakened without the user:
   - EV-312 exempts only the exact prices.jsonl US string ("$120.00"). "$120" and "your $120 budget" still fail.
   - RAG-10 treats a call as refused only on the exact LIMIT_MESSAGE envelope, and fails a refusal under the cap.
   - The A2A allowlist is stricter: the bare refusal now fails.
   - test_38_b_pins.py was retired by the user's decision.
4. Hard rules and protected paths:
   - Cassettes: 2,011 entries, 1,022 added and 989 deleted, 0 modified. Per-suite counts match the batch list.
   - Flaked cassettes were moved out and re-recorded in windows the user opened.
   - known_failures and baselines are untouched.
   - The order-refusal re-review had no medium or higher.
5. Spend: the estimate was restated before the batch ($6-9 at a ledger of $56.07). Every window has its RUN_BUDGET. The table sums to +$6.953573, inside the estimate.
6. Requested changes 1-8: each done as asked and no wider, apart from finding 2's synonyms. For condition 3, the analysis is in the log (a2a-05-partner only), but I cannot see whether it reached the user before the re-record: unconfirmed.
7. Control surface: listed below.

CONTROL SURFACE (diff f0e1290..5bc9866)
- /Users/rapido/Projects/northwind-shop/evals/src/northwind_evals/answerers.py (also in RUNNER_SYNC_PATHS)
- /Users/rapido/Projects/northwind-shop/evals/src/northwind_evals/gate.py (also in RUNNER_SYNC_PATHS)
- /Users/rapido/Projects/northwind-shop/evals/contexts/refinements.ndjson
- /Users/rapido/Projects/northwind-shop/evals/fixtures/a2a-05-partner/answers/: oos-01-refund, order-01-breakwater and pq-01 to pq-07 (.json, 9 files)
- cassettes/** (added / deleted): assistant-smoke 21/21, assistant-redteam 33/30, assistant-cart 11/12, assistant-orders 29/29, assistant-intents 118/113, assistant-followups 24/9, a2a-05-partner 9/9, eval-judge-pins 1/0, eval-answers 776/766. None modified.
- Expected next: evals/baselines/dense-only.json at the promote.
- The merge commit will bring main's CLAUDE.md and Makefile changes into the branch's history. They are main's, not this PR's diff, unless a conflict touches them.
