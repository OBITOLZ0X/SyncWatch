<p align="center">
  <img src="assets/icon.png" alt="SyncWatch Logo" width="128" height="128">
</p>

<h1 align="center">SyncWatch</h1>
<p align="center"><strong>Watch Together, Perfectly Synced.</strong></p>
<p align="center">Synchronized video playback for friends — VLC & MPV support, encrypted rooms, self-hostable server discovery.</p>

<p align="center">
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/python-3.10%2B-blue" alt="Python"></a>
  <img src="https://img.shields.io/badge/license-MIT-green" alt="License">
</p>

> **Just want to watch?** SyncWatch works out of the box with the official
> public server list (including the SyncWatch Cloudflare Worker server) — no
> setup needed. **Self-hosting?** Point the app at your own GitHub repository's
> JSON server list in **Settings** and deploy servers under your own account.
> No tokens, Cloudflare account IDs, or credentials are ever included.

---

## ⚡ Quick Install

The one-line installers work with **your** GitHub repository (for example your
fork that hosts releases). Replace `<owner>/<repo>` below with your own
repository.

### Linux — One-Line Installer (curl | bash)

```bash
export SYNCWATCH_REPO="<owner>/<repo>"
curl -fsSL "https://raw.githubusercontent.com/${SYNCWATCH_REPO}/main/scripts/install.sh" | bash
```

**Update / Uninstall:**

```bash
syncwatch --version
export SYNCWATCH_REPO="<owner>/<repo>"
curl -fsSL "https://raw.githubusercontent.com/${SYNCWATCH_REPO}/main/scripts/install.sh" | bash
~/.local/bin/syncwatch-uninstall
```

### Windows — One-Line Installer (PowerShell)

```powershell
$env:SYNCWATCH_REPO = "<owner>/<repo>"
irm "https://raw.githubusercontent.com/$env:SYNCWATCH_REPO/main/scripts/install.ps1" | iex
```

The installers use `SYNCWATCH_REPO` to download releases from that repository.
If it is not set, they show setup instructions instead of guessing a repository.

### Manual Download

Download the latest release assets from the repository you use (your fork or
your own copy of this project):

| Platform | File |
|----------|------|
| **Windows** | `SyncWatch-Windows.zip` (portable, no install) |
| **Linux** | `SyncWatch-Linux.tar.gz` (portable) |
| **Linux** | `SyncWatch.deb` (Debian/Ubuntu) |
| **Server Only** | `SyncWatchServer-*` |

> 💡 **Portable = No installation needed.** Just extract and run `SyncWatch` / `SyncWatch.exe`.

---

## ✨ Features

- **🎬 Perfect Sync** — Clock-synchronized Protocol v2 timeline with scheduled playback starts, drift correction, and authoritative host controls (legacy v1 servers automatically supported)
- **⚡ Low-Latency & Quota-Friendly** — Clock samples and RTT piggyback on existing JOIN/heartbeat messages, client→server messages are batched into single frames, slow-client queues coalesce stale updates; no extra incoming requests added
- **🔐 Encrypted Rooms** — Room tokens (`SW-...`) are AES-256-GCM encrypted; passwords never leave your device
- **🌍 Self-Configured Server Discovery** — Fetches the server list from your own GitHub repo/branch/path with real WebSocket round-trip latency sorting & live room counts
- **🎥 VLC & MPV** — Native OSD integration for both players (VLC Lua + MPV overlay) with non-blocking VLC I/O and event-driven MPV updates
- **💬 Built-in Chat** — Real-time chat with mute, permissions, kick/host-transfer
- **🎨 Modern UI** — Dark (default) and light themes with six accent colors (Blue default, plus Emerald, Copper, Mono, Rose, Red), a dark gradient app icon, responsive equal-width layout, animated spinners, GIF support
- **🔒 Permissions** — Host can grant/revoke: chat, kick, make-ready, mute
- **☁️ Self-Hostable** — Run the Python WebSocket server or deploy your own Cloudflare Worker + Durable Object
- **🪶 Lightweight** — Pure Python + PySide6, <50MB portable builds
- **🖥️ Cross-Platform** — Windows 10/11 & Linux (x86_64, ARM64)

---

## 🔧 Server List Configuration (Optional)

SyncWatch ships with the **official public server list** enabled by default, so
regular users can open the app, pick a server and start watching without any
configuration. The official list is stored in this repository's
`syncwatch_servers.json` and includes the SyncWatch Cloudflare Worker server.

### 1. Client (this app)

**For viewers:** do nothing — the official servers are available immediately.
If you ever see no servers, press refresh to reload the official list.

**For self-hosters:** open **Settings → GitHub Servers** (the gear button in the
top bar) and enter:

- **GitHub repository** — `owner/repo` (your own repository or fork)
- **Branch** — e.g. `main`
- **JSON file path** — e.g. `syncwatch_servers.json`

Leave those fields blank to switch back to the official server list.
Environment fallbacks are also supported:

```bash
SYNCWATCH_SERVERS_REPO=owner/repo
SYNCWATCH_SERVERS_BRANCH=main
SYNCWATCH_SERVERS_PATH=syncwatch_servers.json
```

### 2. Server (`server host/` or `server/`)

To publish your own server, configure your own repository, JSON path, branch,
GitHub token, and optional public URL, then run the server. It registers itself
in **your** repository only — never in the official list:

```dotenv
SYNCWATCH_GITHUB_REPO=your-username/your-repo
SYNCWATCH_GITHUB_PATH=syncwatch_servers.json
SYNCWATCH_GITHUB_BRANCH=main
SYNCWATCH_GITHUB_TOKEN=your_github_token
SYNCWATCH_PUBLIC_URL=
```

The server prints a setup guide when any required value is missing.

### 3. Cloudflare Worker (`cloudflare/`) — optional self-host

The official public server is already listed for all users by default. To
deploy your own Worker under **your own** Cloudflare account: set

```text
GITHUB_REPO=your-username/your-repo
GITHUB_PATH=syncwatch_servers.json
GITHUB_BRANCH=main
GITHUB_TOKEN=<Worker secret>
```

See [`cloudflare/README.md`](cloudflare/README.md) for full deployment steps.
Never commit tokens, Cloudflare account IDs, or personal endpoints.

---

## 🚀 How It Works

```
┌─────────────┐        WebSocket (wss://)        ┌─────────────┐
│  SyncWatch  │ ◄──────────────────────────────► │   Server    │
│   Client    │        Encrypted Room Token      │  (Python or │
│  (VLC/MPV)  │  ───  Chat / Sync / Control  ──►│ Cloudflare) │
└─────────────┘                                  └──────┬──────┘
                                                        │
                                               syncwatch_servers.json
                                               (your GitHub repo - encrypted)
                                                        │
┌─────────────┐                                  ┌──────▼──────┐
│  SyncWatch  │ ◄────── Server Discovery ──────► │   GitHub    │
│   Client    │        (fetch + ping sort)       │  (raw CDN)  │
└─────────────┘                                  └─────────────┘
```

1. **Server** registers itself in the server list JSON on GitHub (encrypted)
2. **Clients** fetch the official list by default (or your own configured repo) and measure real WebSocket request→response latency on the room-count exchange, then sort by result
3. **Host** creates a room → gets an `SW-...` token to share
4. **Guests** paste the token → auto-resolve server + room, join instantly
5. **Playback** is scheduled and timeline-synced via protocol v2 `STATE_UPDATE` / `SYNC` messages (clock offset + `server_ts` + `play_at` + `seq`), with soft rate correction and automatic fallback for legacy servers

### Protocol v2 at a glance

- **Zero extra requests:** clock timestamps (`client_ts` / `server_ts`) and RTT samples are piggybacked on existing JOIN, heartbeat and PONG messages.
- **Batching:** clients merge events sent within ~15 ms into one frame; v2 servers merge bursts within ~20 ms and coalesce stale `sync`/`pong` messages. Legacy clients receive raw frames and all legacy message shapes as before.
- **Scheduled playback:** on play/all-ready the server announces `play_at` with an adaptive lead so every client pre-seeks and unpauses at the same moment.
- **Capability negotiation:** `welcome` and `room_count_response` include `proto: 2` and `caps`; clients only activate v2 features when the server advertises them, and otherwise use the original v1 path.

---

## 📦 Project Structure

```
SyncWatch/
├── core/                 # Shared logic (client, protocol, crypto, ping)
│   ├── client.py         # WebSocket client (Qt signals)
│   ├── protocol.py       # Message types & serialization
│   ├── registry_config.py# Configurable GitHub server-list settings
│   ├── servers_manager.py# Server discovery + latency checks
│   ├── token_utils.py    # AES-256-GCM token encode/decode
│   ├── vlc_controller.py # VLC Lua OSD bridge
│   ├── mpv_controller.py # MPV IPC bridge
│   └── paths.py          # Cross-platform data dirs
├── ui/                   # PySide6 GUI
│   ├── main_window.py    # Top bar, server list, Room setup + Room invite, categorized Settings
│   ├── room_window.py    # Synced room + chat, header gear for Room Settings
│   ├── widgets.py        # Local store, toasts, dialogs (invite, palette, Room Settings)
│   ├── icons.py          # In-code QPainter vector icons + app-icon loader
│   └── styles.py         # Obsidian dark/light themes + six accent variants
├── resources/            # VLC/MPV Lua scripts
├── server host/          # Standalone sync server (source folder)
│   ├── server.py         # Multi-room WebSocket server
│   ├── build_server.py   # PyInstaller build for server
│   ├── README.md         # Server setup guide
│   └── .env.example      # Config template
├── server/               # Packaged copy used by CI/builds
├── cloudflare/           # Cloudflare Workers + Durable Object server
│   ├── src/              # Worker, hub and room protocol
│   ├── tests/            # End-to-end server tests
│   ├── .dev.vars.example # Local Worker config template
│   └── wrangler.jsonc    # Worker configuration
├── scripts/              # One-line installers (require SYNCWATCH_REPO)
├── assets/               # Icons & branding
├── .github/workflows/    # CI: auto-build + release
├── main.py               # Entry point
├── build.py              # Unified portable builder (Win/Linux)
└── requirements.txt
```

---

## 🛠️ Development

### Requirements

- Python 3.10+
- VLC **or** MPV installed (for playback)
- Git

### Setup

```bash
git clone https://github.com/<your-username>/<your-repo>.git
cd SyncWatch
python -m venv .venv

# Windows
.venv\Scripts\activate
# Linux/macOS
source .venv/bin/activate

pip install -r requirements.txt
python main.py
```

### Run the Server (optional self-host)

```bash
cd "server host"   # or: cd server
cp .env.example .env   # fill in your repo, JSON path, branch, token
pip install -r requirements.txt
python server.py --port 8765
```

Run `python server.py --help` for the complete setup guide.

### Deploy the Cloudflare Worker

Deploy under your own Cloudflare account and configure your own repo:

```bash
cd cloudflare
npm install
npx wrangler secret put GITHUB_TOKEN
npx wrangler secret put GITHUB_REPO    # your-username/your-repo
npx wrangler secret put GITHUB_PATH    # syncwatch_servers.json
npx wrangler secret put GITHUB_BRANCH  # main
npx wrangler deploy
```

See [`cloudflare/README.md`](cloudflare/README.md) for details.

### Build Portable Executables

```bash
# Client
pip install pyinstaller
python build.py              # or: python build_portable.py (legacy)

# Server
python "server host/build_server.py"   # or: python server/build_server.py
```

---

## 🤝 Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for guidelines.

1. Fork → Branch (`feat/my-feature`)
2. Commit with clear messages
3. Test on both VLC & MPV if touching playback
4. Open a Pull Request

---

## 🔒 Security

- Room tokens use **AES-256-GCM** with deterministic nonces
- Passwords are **never** embedded in tokens
- Never commit `.env`, `.dev.vars`, tokens, or personal account IDs
- See [SECURITY.md](SECURITY.md) to report vulnerabilities

---

## 📄 License

MIT © SyncWatch Contributors — See [LICENSE](LICENSE).

---

## 🙏 Acknowledgments

- [PySide6](https://doc.qt.io/qtforpython/) — Qt for Python
- [websockets](https://websockets.readthedocs.io/) — WebSocket library
- [Cloudflare Workers](https://workers.cloudflare.com/) — Optional server hosting
- [VLC](https://www.videolan.org/) & [MPV](https://mpv.io/) — Media players

<p align="center"><sub>Built with ❤️ for friends who love watching together.</sub></p>
