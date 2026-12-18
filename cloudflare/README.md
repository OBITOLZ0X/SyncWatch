# SyncWatch — Cloudflare Workers / Durable Objects server

A port of `server host/server.py` (multi-room SyncWatch WebSocket server) to a
Cloudflare Worker + a single Durable Object (`Hub`) that owns all rooms.

**Public endpoint:** `wss://syncwatch.anyalzbot.workers.dev`

## How it works

```
client ──wss──► Worker (src/index.js) ──► Hub Durable Object (src/hub.js)
                                            ├── rooms: Map<name, Room>  (src/room.js)
                                            └── registers itself + cleans up servers on GitHub
```

- `src/index.js` — Worker entry. `/healthz` returns `ok`; everything else is
  forwarded to the `global` Hub instance.
- `src/hub.js` — WebSocket upgrade, JOIN/ROOM_COUNT dispatch, GitHub server
  registration (`syncwatch_servers.json`), `cleanup_request` handler, and the
  AES-256-GCM helpers compatible with `core/token_utils.py`.
- `src/room.js` — Room state machine: sync/play/pause/heartbeat drift
  correction, chat, ready flow, kick, permissions, mute, host transfer,
  `ready_all` / `unready_all` (taken from `core/server.py`).
- `src/protocol.js` — message types and JSON helpers.

The protocol is byte-for-byte compatible with the Python server, so the
existing SyncWatch client can connect directly with:

```
wss://syncwatch.anyalzbot.workers.dev
```

## Configuration

| Name | Kind | Purpose |
| --- | --- | --- |
| `HUB` | Durable Object binding | The single hub instance (declared in `wrangler.jsonc`) |
| `GITHUB_TOKEN` | Worker secret | Classic PAT with `repo` scope — used to register this server in `OBITOLZ0X/SyncWatch` → `syncwatch_servers.json` and to clean up dead servers |

Secrets are **not** stored in this repo. Set them with:

```powershell
npx wrangler secret put GITHUB_TOKEN
```

or via the API:

```powershell
$body = @{ name = 'GITHUB_TOKEN'; text = '<pat>'; type = 'secret_text' } | ConvertTo-Json -Compress
curl.exe -X PUT "https://api.cloudflare.com/client/v4/accounts/<ACCOUNT_ID>/workers/scripts/syncwatch/secrets" `
  -H "Authorization: Bearer <CF_API_TOKEN>" -H "Content-Type: application/json" --data-binary $body
```

> The GitHub token is never sent to clients. Clients only receive the
> `room_token` the host supplies when creating a room (same as Python).

## Deploy / update

```powershell
cd cloudflare
npm install
$env:CLOUDFLARE_API_TOKEN = '<token with Workers Scripts: Edit>'
$env:CLOUDFLARE_ACCOUNT_ID = 'c4330ea822deab2d7990fd00d478f2ec'
npx wrangler deploy
```

Each deploy restarts the Durable Object; the hub re-registers itself on GitHub
the next time a client connects, updating `last_seen`.

Tail logs:

```powershell
npx wrangler tail
```

## Tests

```powershell
python tests/e2e_test.py wss://syncwatch.anyalzbot.workers.dev
```

Covers join validation, room creation, file info, ready / all-ready, play +
seek sync, heartbeat drift correction, chat, mute user/chat, kick, host
transfer (`room_token`), room deletion and room count.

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
