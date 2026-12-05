# Hosting runbook: the Northwind Shop live demo (H-1, decision 0030)

Every step here runs in **your** terminal, on your machine or on the server, or in a web dashboard. Nothing here runs
from a Claude session. The repo side (proxy, limits, Turnstile, images) is built and tested; this is the server side.

What you get: the portal on your domain, through a named Cloudflare Tunnel (no open inbound port). It has its own
Anthropic key, a $5 daily and $20 total cap, live answers off until you turn them on, a resting fallback that still
replays the suggested questions, and a daily reset at 04:00 UTC.

Settings in this runbook:
- `/opt/northwind`: the checkout on the server.
- `/etc/northwind/`: the settings and secret files (mode 600, outside the checkout).
- `C`: short for `docker compose --env-file /etc/northwind/compose.env -f infra/hosting/compose.hosted.yml`. Run it
  from `/opt/northwind` as the `northwind` user. To set it up: `alias C='docker compose --env-file
  /etc/northwind/compose.env -f infra/hosting/compose.hosted.yml'`.

## 0. The server: Oracle A1 first

1. **Sign up for Oracle Cloud Free Tier** (cloud.oracle.com). Pick your home region carefully, because it can't be
   changed and A1 capacity varies by region. Card verification is normal; Always Free resources are not charged.
2. **Create the A1 instance:** Compute → Instances → Create. Image: Ubuntu 24.04 (aarch64). Shape: Ampere
   `VM.Standard.A1.Flex`, **2 OCPU and 12 GB** (the 2026 Always Free limit; stay inside it, since anything more is
   billed). Boot volume: 100 GB (within the 200 GB free block storage). Paste your SSH public key.
   Networking: a public IPv4 address. In the VCN's security list, allow **inbound 22 only** (the tunnel is outbound).
3. **The usual catches:**
   - "Out of host capacity": try another availability domain, or retry later.
   - Upgrading the account to Pay As You Go makes capacity easier to get, but then anything past the Always Free
     limit is billed, outside the demo's $5/$20 caps. Only if you upgrade: set a budget alert at $1 in Billing
     first, and keep the instance at 2 OCPU and 12 GB.
   - Idle Always Free instances can be reclaimed. A running demo is not idle.
4. **The 48-hour rule:** if sign-up or the A1 instance still fails after 48 hours, switch to the fallbacks in order:
   - **Contabo Cloud VPS 4** (x86, 8 GB, a one-month term), Ubuntu 24.04.
   - Then the **M2 Mac mini or the M1 Max** at home, with Docker Desktop. Same steps from §2 on: the tunnel needs no
     open port at home either.

   Nothing in the repo is pinned to ARM. The images build on the server for its own CPU.

## 1. Harden the server (once)

```
# from your machine
ssh ubuntu@<server-ip>

# on the server
sudo apt update && sudo apt -y full-upgrade
sudo apt -y install unattended-upgrades ufw git
sudo dpkg-reconfigure -plow unattended-upgrades          # answer Yes
sudo sed -i 's/^#\?PasswordAuthentication.*/PasswordAuthentication no/; s/^#\?PermitRootLogin.*/PermitRootLogin no/' /etc/ssh/sshd_config
sudo systemctl restart ssh
sudo ufw default deny incoming && sudo ufw default allow outgoing && sudo ufw allow 22/tcp && sudo ufw enable
```
Check from a second terminal that `ssh` still works before closing the first. On Oracle's Ubuntu images, iptables
rules come preinstalled. Leave them, since ufw adds to them.

## 2. Docker and the service user (once)

```
curl -fsSL https://get.docker.com -o get-docker.sh && less get-docker.sh   # read it, then:
sudo sh get-docker.sh
sudo useradd --system --create-home --shell /bin/bash northwind
sudo usermod -aG docker northwind
sudo mkdir -p /opt/northwind && sudo chown northwind:northwind /opt/northwind
sudo -iu northwind git clone https://github.com/<you>/<repo>.git /opt/northwind
sudo -iu northwind git -C /opt/northwind checkout <the merged main commit you reviewed>
```

**Block the cloud metadata address from every container** (Oracle and Contabo; skip on the Mac). The `app`
container needs the internet for Turnstile's siteverify, and nothing in the demo needs the metadata service at
169.254.169.254. Docker's `DOCKER-USER` chain filters container traffic, so add the rule after every Docker start:
```
sudo tee /etc/systemd/system/northwind-no-metadata.service >/dev/null <<'UNIT'
[Unit]
Description=Drop container traffic to the cloud metadata address
After=docker.service
Requires=docker.service
PartOf=docker.service

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/bin/sh -c 'iptables -C DOCKER-USER -d 169.254.169.254/32 -j DROP 2>/dev/null || iptables -I DOCKER-USER -d 169.254.169.254/32 -j DROP'

[Install]
WantedBy=docker.service
UNIT
sudo systemctl daemon-reload && sudo systemctl enable --now northwind-no-metadata.service
sudo iptables -S DOCKER-USER          # shows: -A DOCKER-USER -d 169.254.169.254/32 -j DROP
```
After §6, check it from inside: `C exec app python -c "import socket; socket.create_connection(('169.254.169.254', 80), 3)"`
must fail with a timeout.

## 3. Domain, Turnstile, tunnel (Cloudflare dashboard)

1. **Domain:** register it (Cloudflare Registrar is at cost) or move its nameservers to Cloudflare. Below it is
   `demo.example.com`; use yours.
2. **Turnstile:** Dashboard → Turnstile → Add widget. Hostname: your domain. Mode: Managed. You get a **site key**
   (public) and a **secret key**.
3. **Named tunnel:** Zero Trust → Networks → Tunnels → Create a tunnel → Cloudflared. Name it `northwind`. Copy the
   **token** from the install command (the long string after `--token`). Skip their install step: compose runs
   cloudflared. Then Public Hostname → add: your domain, service `HTTP`, URL `web:8080`. That is the only
   service cloudflared can reach: compose puts each pair of services on its own internal network, so a
   mistyped `app:8000` or `hosted-proxy:8790` fails instead of exposing them.
4. **Bot Fight Mode:** Security → Bots → on.
5. **Rate-limit rule** (the free plan has one): Security → WAF → Rate limiting rules → Create. If URI Path equals
   `/api/chat` and the method is POST: 10 requests per 10 seconds per IP → Block for 10 seconds. This is the outer
   bound. The gateway's own limits (20 per session, 40 per IP a day) are the inner one.
6. SSL/TLS → Edge Certificates: Always Use HTTPS on, minimum TLS 1.2.

## 4. The hosting key (Anthropic Console)

Create a **separate workspace** (for example `northwind-hosted`) with a **spend limit**, for example $25 a month. That
limit is a cap outside the code. Create an API key in that workspace. It is used by the hosted proxy only. It is never
the runner's key, and it never goes into the repo, a CI secret or a chat.

## 5. Settings and secret files (once, mode 600)

```
sudo install -d -m 700 -o northwind -g northwind /etc/northwind
sudo -iu northwind
umask 077
cat > /etc/northwind/compose.env <<'EOF'
POSTGRES_PASSWORD=<a long random string: openssl rand -hex 24>
NORTHWIND_DOMAIN=demo.example.com
TURNSTILE_SITE_KEY=<site key>
HOSTED_LIVE=0
EOF
printf 'NORTHWIND_HOSTED_API_KEY=%s\n' "$(read -rs -p 'hosted key: ' k; echo "$k")" > /etc/northwind/hosted-key.env; echo
printf 'TURNSTILE_SECRET_KEY=%s\n'    "$(read -rs -p 'turnstile secret: ' k; echo "$k")" > /etc/northwind/turnstile.env; echo
printf 'TUNNEL_TOKEN=%s\n'            "$(read -rs -p 'tunnel token: ' k; echo "$k")" > /etc/northwind/tunnel.env; echo
ls -l /etc/northwind            # every file -rw------- northwind
```
`read -s` keeps the secrets out of the shell history. Only the hosted-proxy container gets `hosted-key.env`. The app
container refuses to start if the key is in its environment.

## 6. Build, one-time init, first ingest

```
cd /opt/northwind
C build                                         # builds for this server's CPU; 10–20 minutes the first time
# One-time ledger init. Without this file live stays off: "no ledger" never means "$0 spent".
C run --rm --no-deps --entrypoint sh hosted-proxy -c 'touch /var/lib/northwind/hosted/ledger.jsonl && ls -l /var/lib/northwind/hosted'
C up -d db
C run --rm app python -m northwind_rag.cli --fixtures data/fixtures      # the RAG index; idempotent, no LLM
C up -d
C ps                                            # all five running
C logs hosted-proxy | tail -3                   # "hosted proxy on :8790, live now: False"
```

**Pin the images** once they are pulled. `C images` shows them. Then replace `caddy:2-alpine`,
`cloudflare/cloudflared:latest`, `node:24-slim` and `python:3.12-slim` with `name@sha256:<digest>` in your server's
copy, or ask for a follow-up row to commit the digests.

## 7. Check it (live still off)

1. Open `https://demo.example.com`. You see the AI disclosure, the resting banner and the Turnstile widget.
2. Pass the widget and click a suggested question. You get the recorded answer, at $0.
3. Type a question of your own. You get "The live demo is resting, and this question has no recorded answer. Try one
   of the suggested questions."
4. `C exec hosted-proxy python -m northwind_hosting.spend` shows `$0.0000` today and in total.

## 8. Live on, off, and spend

- **Turn live on:** set `HOSTED_LIVE=1` in `/etc/northwind/compose.env`, then `C up -d hosted-proxy`.
- **Off-switch, immediate, no restart:** `C exec hosted-proxy touch /var/lib/northwind/hosted/HOSTED_LIVE_OFF`
- **On again:** `C exec hosted-proxy rm /var/lib/northwind/hosted/HOSTED_LIVE_OFF`
- **Spend:** `C exec hosted-proxy python -m northwind_hosting.spend` shows today (UTC), the total, both caps and the
  off-switch. Open reservations count at their worst case.
- **Caps:** `HOSTED_DAILY_CAP_USD` and `HOSTED_TOTAL_CAP_USD` in `compose.env` (defaults 5 and 20), then
  `C up -d hosted-proxy`. At either cap live stops by itself and the demo rests. After the total cap only a new
  ledger restarts live spending; keep the old one for your records.
- **If the proxy log says `blocked-key`** (a piece of the key seen in a response): live is latched off and the
  proxy has set the off-switch, so a restart stays off. Rotate the key in the Console every time, update
  `hosted-key.env`, `C up -d hosted-proxy`, then remove the off-switch (above). `blocked-key-noflag` means the
  flag could not be written: live is still off until a restart, so rotate before anything restarts the proxy.

### The public staff console and what visitors type

The staff console (`/staff`) is public, with decision 0029's notice, and it shows what visitors type: on a public
site that is real data, not synthetic (your decision, 2026-12-05; decision 0030). It is kept in the demo store
volume until you purge it.

- **Console off:** add `DEMO_STAFF_DASHBOARD=0` to `/etc/northwind/compose.env`, then `C up -d app`. Every staff
  path then answers 404 and nothing more is written to the store. **On again:** remove the line (the default is
  on), then `C up -d app`. Either way the restart also clears carts, conversations and limits, as the daily reset
  does.
- **Empty the demo store** (what `make demo-purge` runs). Stop the gateway first, since a running one would keep
  writing after the purge. Not near 04:00 UTC: the daily reset's `restart app` would start it again mid-purge.
  ```
  C stop app
  C run --rm --no-deps app python -m northwind_gateway.demo_purge   # prints the counts, asks you to type: purge
  C start app
  ```

## 9. Daily reset at 04:00 UTC

```
sudo cp /opt/northwind/infra/hosting/northwind-reset.service /opt/northwind/infra/hosting/northwind-reset.timer /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now northwind-reset.timer
systemctl list-timers northwind-reset.timer      # next run 04:00 UTC
```
The reset restarts only the `app` container. That clears carts, conversations, demo orders, Pay (demo) stock and
the message limits. The ledger, the off-switch and the demo store (on volumes) stay. Emptying the demo store is by
hand, in §8 ("Empty the demo store").

## 10. Updating

```
cd /opt/northwind
git fetch && git log --oneline HEAD..origin/main     # read what changed
git merge --ff-only origin/main
C up -d --build
```

## 11. Taking it down

`C down` stops everything and keeps the volumes. `C down -v` also deletes the index, the ledger and the demo store.
Delete the tunnel in Zero Trust and the key in the Console when you are finished.
