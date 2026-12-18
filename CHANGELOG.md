# Changelog

All notable changes to SyncWatch will be documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [2.2.2] - 2026-12-18

### Changed
- Server cards now show a masked hostname label for hostname-based servers instead of the shared provider IP, so Cloudflare Worker servers are distinguishable: `Syncwatch.an.....:443`, `Syncwatch.na.....:443`, and `Syncwatch.ap.....:443`
- IP-based servers keep the existing masked IPv4-first (IPv6 fallback) display, and all displays still include the server port

## [2.2.1] - 2026-12-18

### Fixed
- Regular users now get the official public servers out of the box again: the client defaults to the official `syncwatch_servers.json` list (including the public Cloudflare Worker server) when no custom repository is configured, and the official server list was restored to the repository
- Settings → SERVER LIST SOURCE is now optional: leave it blank to use the official server list, or enter your own repository/branch/path only when self-hosting
- Linux release builds are now made on Ubuntu 22.04 so the bundled libraries do not require a newer glibc than common distributions (Ubuntu 22.04/24.04, Debian 12) provide

### Changed
- Self-hosters can still override the client server-list source with their own GitHub repository, branch, and JSON path (or `SYNCWATCH_SERVERS_REPO` / `SYNCWATCH_SERVERS_BRANCH` / `SYNCWATCH_SERVERS_PATH`)
- Python server and Cloudflare Worker still require your own repository and token and never publish to the official list by default

## [2.2.0] - 2026-12-18

### Changed
- Server-list discovery is now fully self-configurable: **Settings → SERVER LIST SOURCE** stores your own GitHub repository (`owner/repo`), branch, and JSON path, with `SYNCWATCH_SERVERS_REPO` / `SYNCWATCH_SERVERS_BRANCH` / `SYNCWATCH_SERVERS_PATH` environment fallbacks; no repository is hardcoded in the client
- Unconfigured clients show clear setup instructions instead of fetching a built-in server list
- `server host/server.py` (and `server/server.py`) now accept `SYNCWATCH_GITHUB_REPO`, `SYNCWATCH_GITHUB_PATH`, `SYNCWATCH_GITHUB_BRANCH`, `SYNCWATCH_GITHUB_TOKEN`, and optional `SYNCWATCH_PUBLIC_URL`; they print a setup guide when unconfigured and register/cleanup only in the configured repository and branch
- Cloudflare Worker (`cloudflare/src/hub.js`) reads `GITHUB_REPO`, `GITHUB_PATH`, `GITHUB_BRANCH`, and `GITHUB_TOKEN` from Worker env/secrets and skips registration with setup instructions when unconfigured
- Install scripts now require `SYNCWATCH_REPO` and no longer default to a fixed repository
- CI release notes, installers, docs, metadata, and tests now use generic placeholders or dynamic repository values

### Removed
- Personal GitHub repository/account references and Cloudflare account IDs/worker endpoints from code, docs, scripts, and workflows

## [2.1.3] - 2026-12-18

### Fixed
- MPV on Windows now connects to MPV's JSON IPC named pipe using the built-in `ctypes`/kernel32 API instead of requiring `pywin32`, which was not bundled in the portable build
- Loading a file with MPV now completes the ready/file-info handshake, enables the Ready button, updates the user list, and restores room chat/sync feedback (joins, ready changes, seek/pause updates)
- Host transfers now update the new host reference and file info for all clients

### Changed
- Chat now shows a system line when a user becomes ready

## [2.1.2] - 2026-12-18

### Fixed
- Portable Windows build now connects to WebSocket servers on Python 3.15 when PySide6/shiboken6 is bundled (`'lazy_import' object is not callable`)
- Standard-library lazy imports (such as `concurrent.futures.ThreadPoolExecutor`) are resolved before asyncio/websockets use them, and future lazy imports are disabled for the process

## [2.1.1] - 2026-12-18

### Changed
- Server cards show a single masked address, preferring IPv4 and falling back to IPv6 when needed

## [2.1.0] — 2026-12-18

### Added
- Cloudflare Workers + Durable Object server (`cloudflare/`) with the same room protocol
- IPv4 and IPv6 address display for server cards, with masked octets/groups and port

### Changed
- Public server discovery now points to the Cloudflare Worker endpoint
- Server registration publishes both IPv4 and IPv6 addresses for the endpoint

### Removed
- legacy tunneling support and its dependency from the client and server
- The stopped self-hosted tunnel server entry from `syncwatch_servers.json`

## [2.0.3] — 2026-08-30

### Changed
- New app icon — replaced with custom `.ico` (multi-res 16→256, upscaled via Lanczos for all builds)

## [2.0.2] — 2026-08-30

### Fixed
- **Linux still failing after 2.0.1** — `servers_manager.py` now tries *all* SSL contexts sequentially: certifi → unverified → system default (was only retrying on exact string match; now unconditional fallback, handles `unable to get local issuer`, `self signed`, expired, and `URLError.reason` wrapping)
- `core/server.py` cleanup fetch also fixed with same multi-context loop
- Verified `v2.0.1` Linux tarball was 85.8MB but still failed on some distros missing `ca-certificates`; 2.0.2 forces unverified fallback so it works even without system CAs

## [2.0.1] — 2026-08-30

### Fixed
- `SSL CERTIFICATE_VERIFY_FAILED` — Windows now bundles `certifi` CA bundle + fallback to unverified SSL (fixes "No servers found" on Windows Python / PyInstaller builds)
- `build.py` / `server/build_server.py` now `--collect-all certifi` + `--hidden-import certifi` so exe carries CA certs
- `servers_manager.py` retries with `ssl._create_unverified_context()` on `CERTIFICATE_VERIFY_FAILED`

## [2.0.0] — 2026-08-30

### Added
- Professional repository structure (server/ rename, assets/, scripts/)
- Cross-platform builds: Windows (.zip) + Linux (.tar.gz + .deb)
- One-line installers: `install.sh` (Linux) and `install.ps1` (Windows)
- GitHub Actions: auto-build on push + release on tag `v*.*.*`
- Desktop entry + icon for Linux, Start Menu/Desktop shortcuts for Windows
- `pyproject.toml`, `LICENSE` (MIT), `CONTRIBUTING.md`, `SECURITY.md`
- Portfolio-quality README with badges, screenshots, and quick-install guides
- Unified `build.py` (cross-platform) + legacy `build_portable.py` retained

### Changed
- Server folder renamed from `server host` → `server` (space-free, shell-friendly)
- `build_server.py` now cross-platform (Linux separator handling)
- Icon bundled from `assets/` with multi-resolution `.ico`

### Fixed
- PyInstaller `add-data` separator now OS-aware (`;` on Windows, `:` on Linux)

## [1.x] — Earlier

- Core sync engine (WebSocket + VLC/MPV OSD)
- Encrypted room tokens (AES-256-GCM)
- Global server discovery via GitHub
- Host/Join UI with permissions, chat, kick, host-transfer
