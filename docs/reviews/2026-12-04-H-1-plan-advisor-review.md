# H-1 plan revision 1: advisor-reviewer (2026-12-04)

Input: `docs/reviews/2026-12-04-H-1-plan.md` after the user's picks and the six additions from the
user's advisor; the revision diff; the hosting input; PROGRESS Open items; CLAUDE.md. Verdict:
**findings**, 3 medium and 5 low. No high. All are answered in the plan (triage below).

## Findings (summary of the report)

1. (medium) "One flag `write_cassettes=False`" is not supported by the code: `live` mode never serves
   cassettes (`proxy.py:435`), `record` writes them (`:611`), `ProxyState.calls` grows without
   bound even with no log (`:301`), replay keeps a miss list and builds a diff (`:457-475`), `Ledger`
   has no daily cap and treats a missing file as $0 and creates it (`ledger.py:127, 137-138, 150`),
   and the key-leak scan runs only with the runner's `Gate`, with streamed responses bypassing it
   (`:571-576, 607`). Fix: give `northwind_hosting` its own handling and ledger, or list every
   `llm-replay` change (a `RUNNER_SYNC_PATHS` path, so anything beyond one flag is stop 7), and
   scan non-streamed and error bodies.
2. (medium) The control-surface list is missing `uv.lock`, `services/hosting/pyproject.toml`, any new
   `conftest.py`, `apps/portal/package.json` (if Turnstile adds a package) and `services/llm-replay/**`
   (if the hook is used).
3. (medium, hard rule 4) "Only from the server's environment" contradicts "a key file outside the
   repo". Fix: an env file outside the repo, service-user owned, mode 600, given by compose `env_file:`
   to the hosted-proxy container only. Name the `.dockerignore` patterns.
4. (low) Refusing every request with no `CF-Connecting-IP` contradicts "demo-status 200 in every
   mode" and breaks container health checks. Name the routes and the exemptions.
5. (low) The ledger is checked only at start, and `Ledger` recreates a missing file at $0. Check it
   before every live admission.
6. (low) The revision dropped "I check here that it builds for arm64" without being asked. Point it
   out to the user, and add the arm64 build to the runbook.
7. (low) How the gateway "refuses to start with more than one worker" isn't stated. Name the
   mechanism, for example an entrypoint with `workers=1` that refuses `WEB_CONCURRENCY` > 1.
8. (low) `touch` on the host does not reach a named volume. Give the `docker compose exec` command
   in the runbook.

Also confirmed: the six points and P1–P6 are all present, P1 is $5 from the user's typed line, and
"does not touch `output_check.py`, `prompt.py`, `tools.py`" holds as far as checked.

## Triage (all answered in the plan)

1. `northwind_hosting` gets its own request handling around `CassetteStore` (read only) and its own
   ledger and caps. `llm-replay` is not touched; any need to change it is stop 7. Every body
   (streamed, non-streamed, error) and every log line is scanned for the key.
2. The control-surface list is completed. Turnstile is a script tag, not a package.
3. The key wording is fixed: an env file outside the repo, mode 600, the hosted-proxy container only
   via `env_file:`. The `.dockerignore` patterns are named.
4. The refusal covers the limited routes only. `/api/demo-status` and `/api/healthz` are exempt and
   tested.
5. The ledger is checked before every live call. The hosted ledger never creates its file. Tested
   with the file removed mid-run.
6. Accepted as the session's own change, and told to the user: Docker is terminal-only in this
   sandbox, so the arm64 build is a runbook step.
7. `python -m northwind_gateway.serve` (`workers=1`, refuses `WEB_CONCURRENCY` > 1), pinned with the
   compose command.
8. The runbook's off-switch step gives the exact `docker compose exec` command.
