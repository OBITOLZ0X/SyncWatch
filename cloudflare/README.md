# SyncWatch — Cloudflare Workers / Durable Objects server

A port of `server host/server.py` (multi-room SyncWatch WebSocket server) to a
Cloudflare Worker + a single Durable Object (`Hub`) that owns all rooms.

Deploy this under **your own** Cloudflare account and configure it to publish
to **your own** GitHub repository's server-list JSON file. No account ID,
worker URL, or GitHub repository is hardcoded in this project.

## How it works

```
client ──wss──► Worker (src/index.js) ──► Hub Durable Object (src/hub.js)
                                            ├── rooms: Map<name, Room>  (src/room.js)
                                            └── registers itself + cleans up servers in YOUR repo
```

- `src/index.js` — Worker entry. `/healthz` returns `ok`; everything else is
  forwarded to the `global` Hub instance.
- `src/hub.js` — WebSocket upgrade, JOIN/ROOM_COUNT dispatch, GitHub server
  registration (your configured repo/branch/path), `cleanup_request` handler,
  and the AES-256-GCM helpers compatible with `core/token_utils.py`.
- `src/room.js` — Room state machine: protocol v2 clock-synced timeline
  (`server_ts` / `seq` / `play_at`), scheduled playback, adaptive lead, drift
  correction, server→client batching + slow-client coalescing, chat, ready
  flow, kick, permissions, mute, host transfer, `ready_all` / `unready_all`.
  Legacy clients keep the original raw frame behaviour.
- `src/protocol.js` — message types, protocol version/capabilities and JSON helpers.

The protocol is byte-for-byte compatible with the Python server for legacy
messages, and protocol v2 fields are strictly additive, so the SyncWatch client
can connect directly with your own worker URL. Older deployed Workers that do
not advertise v2 capabilities keep working in client compatibility mode:

```
wss://<your-worker>.<your-subdomain>.workers.dev
```

### Protocol v2 & quota notes

- `welcome` and `room_count_response` advertise `proto: 2` and
  `caps: ["clock", "sched", "batch"]`. Clients only enable clock sync,
  scheduled playback and batching when these capabilities are present.
- Clock samples are piggybacked on the existing JOIN and heartbeat
  (`state_update` heartbeat) messages; `pong` replies echo `client_ts` with
  `server_ts`. No extra incoming messages are sent per client.
- v2 clients may send `{"type": "batch", "messages": [...]}`; each inner
  message is processed in order. The Worker merges outgoing bursts within
  ~20 ms into one `batch` frame for v2 clients and coalesces stale queued
  `sync`/`pong` messages. Legacy clients still receive raw frames only.
- Every incoming WebSocket message (including each message inside an incoming
  `batch` frame, but not outgoing server frames) still counts as one Durable
  Object request, so heartbeat frequency and free-plan limits are unchanged.

## Configuration

| Name | Kind | Purpose |
| --- | --- | --- |
| `HUB` | Durable Object binding | The single hub instance (declared in `wrangler.jsonc`) |
| `GITHUB_REPO` | Worker var/secret | **Your own** GitHub repository as `owner/repo` (e.g. `your-name/your-repo`) |
| `GITHUB_PATH` | Worker var/secret | Optional JSON file path (default `syncwatch_servers.json`) |
| `GITHUB_BRANCH` | Worker var/secret | Optional branch name (default `main`) |
| `GITHUB_TOKEN` | Worker secret | GitHub token with read/write access to your repository's contents |
| `HUB_LOCATION_HINT` | Worker var/secret | Optional region hint for the Durable Object when first created: `wnam`, `enam`, `sam`, `weur`, `eeur`, `apac`, `me`, or `afr`. Cloudflare still picks the exact colo/country |

Use the **same** `GITHUB_REPO` / `GITHUB_PATH` / `GITHUB_BRANCH` in the
SyncWatch client Settings under **SERVER LIST SOURCE** so clients fetch the
list from your repository.

If `GITHUB_REPO` or `GITHUB_TOKEN` is missing, the Worker still serves rooms
but skips registration and logs setup instructions — it never falls back to
someone else's repository.

Secrets are **not** stored in this repo. For local development copy
`.dev.vars.example` to `.dev.vars` (already gitignored), or set Worker
secrets/vars with Wrangler:

```powershell
cd cloudflare
npx wrangler secret put GITHUB_TOKEN
# Set the repo settings as vars/secrets too (use your own values):
npx wrangler secret put GITHUB_REPO
npx wrangler secret put GITHUB_PATH
npx wrangler secret put GITHUB_BRANCH
```

> `GITHUB_REPO`, `GITHUB_PATH`, and `GITHUB_BRANCH` are non-sensitive; you may
> also define them in `wrangler.jsonc` under `"vars"` in your own deployment
> or in the Cloudflare dashboard. `GITHUB_TOKEN` must stay a secret.

> The GitHub token is never sent to clients. Clients only receive the
> `room_token` the host supplies when creating a room (same as Python).

## Deploy / update

Use your own Cloudflare account ID and API token (never commit them):

```powershell
cd cloudflare
npm install
$env:CLOUDFLARE_API_TOKEN = '<your token with Workers Scripts: Edit>'
$env:CLOUDFLARE_ACCOUNT_ID = '<your Cloudflare account ID>'
npx wrangler deploy
```

Each deploy restarts the Durable Object; the hub re-registers itself in your
GitHub repository the next time a client connects, updating `last_seen`.

Tail logs:

```powershell
npx wrangler tail
```

## Tests

Pass your deployed worker URL explicitly:

```powershell
python tests/e2e_test.py wss://<your-worker>.<your-subdomain>.workers.dev
```

Covers join validation, room creation, file info, ready / all-ready, play +
seek sync, heartbeat drift correction, chat, mute user/chat, kick, host
transfer (`room_token`), room deletion and room count.

Run the protocol v2 + legacy compatibility suite against either the Worker or
the Python server:

```powershell
python tests/v2_test.py wss://<your-worker>.<your-subdomain>.workers.dev
python tests/v2_test.py ws://127.0.0.1:8765
```

It verifies clock echo, incoming/outgoing batching, scheduled playback ordering
and adaptive lead, host/non-host heartbeat rules, drift correction cooldown,
legacy raw-frame delivery, kick and host transfer.

## Free-plan notes

- Durable Objects on the Workers Free plan: 100,000 requests/day and 13,000
  GB-s/day. Every **incoming** WebSocket message counts as one request, so a
  ~4-person, 2-hour watch party (1 heartbeat/sec per client) is ~30k requests.
  Outbound broadcasts do not count as requests.
- No sleeping/cold starts while clients are connected.
- The cleanup probe uses an outbound WebSocket handshake instead of the TCP
  ping used by the Python server (Workers have no raw TCP ping).
- If the repo file `syncwatch_servers.json` is ever corrupted, restore the last
  good commit before the next DO restart, otherwise the hub starts a fresh list.
