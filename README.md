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

> **Bring your own server list.** SyncWatch does not hardcode anyone's GitHub
> repository, Cloudflare account, or server endpoint. You point it at your own
> GitHub repository's JSON server list in **Settings**, and deploy servers
> under your own account.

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

- **🎬 Perfect Sync** — Frame-accurate playback synchronization across all participants (host controls, guests follow)
- **🔐 Encrypted Rooms** — Room tokens (`SW-...`) are AES-256-GCM encrypted; passwords never leave your device
- **🌍 Self-Configured Server Discovery** — Fetches the server list from your own GitHub repo/branch/path with latency-based sorting & live room counts
- **🎥 VLC & MPV** — Native OSD integration for both players (VLC Lua + MPV overlay)
- **💬 Built-in Chat** — Real-time chat with mute, permissions, kick/host-transfer
- **🎨 Modern UI** — Dark theme, responsive layout, animated spinners, GIF support
- **🔒 Permissions** — Host can grant/revoke: chat, kick, make-ready, mute
- **☁️ Self-Hostable** — Run the Python WebSocket server or deploy your own Cloudflare Worker + Durable Object
- **🪶 Lightweight** — Pure Python + PySide6, <50MB portable builds
- **🖥️ Cross-Platform** — Windows 10/11 & Linux (x86_64, ARM64)

---

## 🔧 Configure Your Own Server List

SyncWatch has **no built-in public server registry**. Every user hosts their
own list so nothing is published to someone else's repository.

### 1. Client (this app)

Open **Settings → SERVER LIST SOURCE** and enter:

- **GitHub repository** — `owner/repo` (your own repository or fork)
- **Branch** — e.g. `main`
- **JSON file path** — e.g. `syncwatch_servers.json`

Environment fallbacks are also supported:

```bash
SYNCWATCH_SERVERS_REPO=owner/repo
SYNCWATCH_SERVERS_BRANCH=main
SYNCWATCH_SERVERS_PATH=syncwatch_servers.json
```

If nothing is configured, the Host tab shows setup instructions instead of
fetching a list.

### 2. Server (`server host/` or `server/`)

Configure your own repository, JSON path, branch, GitHub token, and optional
public URL, then run the server. It registers itself in **your** repository:

```dotenv
SYNCWATCH_GITHUB_REPO=your-username/your-repo
SYNCWATCH_GITHUB_PATH=syncwatch_servers.json
SYNCWATCH_GITHUB_BRANCH=main
SYNCWATCH_GITHUB_TOKEN=your_github_token
SYNCWATCH_PUBLIC_URL=
```

The server prints a setup guide when any required value is missing.

### 3. Cloudflare Worker (`cloudflare/`)

Deploy the Worker under **your own** Cloudflare account and set:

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

1. **Server** registers itself in your `syncwatch_servers.json` on GitHub (encrypted)
2. **Clients** fetch that list from your configured repo, measure TCP latency, sort by proximity
3. **Host** creates a room → gets an `SW-...` token to share
4. **Guests** paste the token → auto-resolve server + room, join instantly
5. **Playback** is synced via `STATE_UPDATE` messages (play/pause/seek)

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
│   ├── main_window.py    # Host/Join/Settings tabs
│   ├── room_window.py    # Synced room + chat
│   └── styles.py         # Dark theme tokens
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
