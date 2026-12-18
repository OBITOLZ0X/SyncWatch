# SyncWatch Server

Standalone multi-room WebSocket server for SyncWatch.

This server publishes itself to **your own** server-list file in **your own**
GitHub repository. Nothing is published to any repository owned by someone
else, and no repository or Cloudflare account is hardcoded.

## Quick Start

1. Create your own GitHub repository (or use your own fork) and add an empty
   server-list JSON file, for example `syncwatch_servers.json`:

   ```json
   []
   ```

2. Create a GitHub token that can read and write repository contents
   (fine-grained token with Contents: Read and write for that repository, or
   a classic PAT with `repo` scope).

3. Configure this server:

   ```bash
   cp .env.example .env
   ```

   Edit `.env` (or set environment variables):

   ```dotenv
   SYNCWATCH_PORT=8765
   SYNCWATCH_GITHUB_REPO=your-username/your-repo
   SYNCWATCH_GITHUB_PATH=syncwatch_servers.json
   SYNCWATCH_GITHUB_BRANCH=main
   SYNCWATCH_GITHUB_TOKEN=your_github_token
   # Optional public URL:
   # SYNCWATCH_PUBLIC_URL=ws://YOUR_PUBLIC_ADDRESS:8765
   # or for Cloudflare Workers:
   # SYNCWATCH_PUBLIC_URL=wss://your-worker.your-subdomain.workers.dev
   ```

4. Install dependencies and run:

   ```bash
   pip install -r requirements.txt
   python server.py
   ```

   When configured, the server registers itself in your repository's JSON
   file. If configuration is missing, the server prints a setup guide and
   runs without registration.

5. In the SyncWatch client open **Settings → SERVER LIST SOURCE** and enter
   the **same** repository (`owner/repo`), branch, and JSON file path. The
   client then fetches the server list from your repository only.

Or build a portable binary:

```bash
python build_server.py
./SyncWatchServer/server       # Linux
SyncWatchServer\server.exe     # Windows
```

## Environment Variables

| Variable | Required | Description |
|----------|----------|-------------|
| `SYNCWATCH_GITHUB_REPO` | Yes (for discovery) | Your GitHub repository as `owner/repo` |
| `SYNCWATCH_GITHUB_TOKEN` | Yes (for discovery) | GitHub token with read/write access to that repository's contents |
| `SYNCWATCH_GITHUB_PATH` | No | Server-list JSON path in your repo (default `syncwatch_servers.json`) |
| `SYNCWATCH_GITHUB_BRANCH` | No | Branch containing the JSON file (default `main`) |
| `SYNCWATCH_PUBLIC_URL` | No | Public URL announced to clients. Defaults to `ws://<public-ip>:<port>` |
| `SYNCWATCH_PORT` | No | Port (default `8765`) |

CLI flags are also available: `--port`, `--host`, `--repo`, `--path`,
`--branch`, `--github-token`, `--public-url`. Run `python server.py --help`
for the full setup guide.

## Cloudflare Worker

The same SyncWatch protocol can be hosted on Cloudflare Workers with a Durable
Object hub using **your own** Cloudflare account and **your own** GitHub
server-list repository. See [`cloudflare/README.md`](../cloudflare/README.md)
for deployment and testing instructions. Configure the Worker with:

- `GITHUB_REPO` = `your-username/your-repo`
- `GITHUB_PATH` = `syncwatch_servers.json`
- `GITHUB_BRANCH` = `main`
- `GITHUB_TOKEN` = your GitHub token (stored as a Worker secret)

Use the same repository/branch/path in the SyncWatch client Settings.

## Docker

Docker packaging is not included yet. Use the Python server or build a
portable binary with `build_server.py`.
