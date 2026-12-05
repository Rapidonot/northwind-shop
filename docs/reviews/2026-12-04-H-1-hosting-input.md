# H-1 hosting: input for the plan (advisor, 2026-12-04)

Copied from the project's advisor notes (draft hosting decision, updated 2026-12-03 with the user's
provider choice). Not a decision yet: H-1 records it under the next free decision number. Also read
PROGRESS "Open items" for every item owned by H-1 (cart-write churn F5, the replay-miss wording and cap,
the signed-in suggestion misses, the `/api/staff/*` rate limit).

The user, 2026-12-04: row #40 (footnote order) is dropped as cosmetic; record that in PROGRESS with H-1.

---

# Hosting decision (draft): hosted live demo

## Decision

Host Northwind Shop publicly with a live API key and its own capped budget. CI, tests and evals stay
replay-only. Decision 0021 still holds; hosting brings back only what is listed here.

## Provider (the user, 2026-12-03)

**Try first: Oracle Cloud Always Free, behind Cloudflare.**
- Server: one `VM.Standard.A1.Flex` (ARM), **2 OCPU / 12 GB** (the 2026 Always Free limit), Ubuntu
  (aarch64), boot volume within the 200 GB free block storage. Runs the same Docker setup as the Macs
  (Postgres + pgvector, gateway, MCP servers, proxy); ARM images, as on the Macs.
- Known catches: "Out of capacity" when creating A1 instances in busy regions; the home region can't be
  changed later; Oracle can reclaim Always Free instances it judges idle; stay inside 2 OCPU / 12 GB.
- In front, Cloudflare Free: own domain (~US$10/yr via Cloudflare Registrar), **a named Cloudflare
  Tunnel** (no inbound ports open on the server; quick trycloudflare.com tunnels are NOT usable: no SSE,
  which the chat needs), Turnstile bot check, Bot Fight Mode, one free rate-limiting rule on the chat
  endpoint.
- **Fallbacks, in order (the user, 2026-12-04):** (1) Contabo Cloud VPS 4, 4 vCPU / 8 GB / 100 GB SSD,
  x86, about EUR 5.50/month excl. VAT on a one-month term (from comparison sites, Oct-Nov 2026: confirm
  on Contabo's page; no 24-month term); (2) last, a Mac at home with the same tunnel: the M2 Mac mini
  (8 GB, give Docker 4-5 GB) or the old M1 Max. Hetzner is out (its CX plans were listed as unavailable
  in Nov 2026). The paid fallback is x86, so the images build on the server with no architecture pin;
  the Docker setup then moves between all three unchanged.

## H-1: minimum protection (one row, one security pass)

- **Key and spend:** a separate hosting key, not the runner key, kept only in the server's environment
  (never in the repo or the browser). A daily cap and a total cap. When a cap is hit, live calls stop
  (a "live demo is resting" banner; replay fallback where recordings exist). One environment variable
  switches live mode off.
- **No recording of visitors:** live hosted calls never write cassettes or logs into the repo, because
  the repo is public.
- **Abuse limits:** messages per session and per IP, a message-length cap, and Turnstile before a chat
  starts; Cloudflare's rate-limit rule in front as a second layer.
- **Isolation:** each session has its own cart and orders; demo data resets daily; BE-04's 15-minute
  holds stop abandoned carts draining stock.
- **Honesty:** the demo banner and the public-dashboard notice by the chat box (OPS-1). The dashboard
  keeps lifetime history by the user's decision, with `make demo-purge` available.
- **Server hardening:** SSH by key only, no inbound HTTP (tunnel outbound only), automatic security
  updates, the API key readable only by the service user.
- **Tests:** failing-first tests for the rate limit, the cap stop and session isolation.

## User to decide (ask as short picks in the plan)

- Budget: the daily and total caps (the user's own credit after Dec 22). One answer costs about
  US$0.02-0.04.
- The limit numbers, for example 20 messages per session.
- The domain name.
