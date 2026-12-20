# Changelog

All notable changes to SyncWatch will be documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [3.0.0] - 2026-12-20

### Highlights
SyncWatch 3.0 is the first major release of the modernized client. It rolls up the complete UI redesign, the protocol v2 sync stack, and the Cloudflare Worker server work from the 2.1–2.6 series into one stable release, including every fix shipped through 2.6.10.

### Added
- Modern single-screen main window: server discovery on the left and Host (Room setup) + Join (Room invite) on the right in equal-width columns, with a persistent top bar (brand block, Best Server banner, command palette, shortcuts, Settings) and no page switching needed to host or join
- Dedicated categorized Settings view (Appearance & UI, Player & Paths, GitHub Servers) and a Room Settings dialog (`Ctrl+,`) for theme, accent color with live preview and Cancel revert, and VLC/MPV selection and executable paths applied immediately (re-synced if a file is already playing)
- Dark (default) and light themes with six accent palettes — Blue (default), Red, Emerald, Copper, Mono and Rose — plus compact mode, reduced motion, command palette (`Ctrl+K`), keyboard shortcuts overlay (`F1`), and a local QR-code invite sheet
- Redesigned Room window with host/guest and connection pills, an Invite sheet that reveals the token/password only on demand, a participants panel with a live Sync Health card (drift, RTT, clock offset, timeline seq, protocol, quality, state), a Chat tab limited to user messages and GIFs, and an Activity tab that records system, playback and connection events with cross-source deduplication
- Sync protocol v2: clock sync without extra requests, scheduled synchronized playback (`play_at` / `seq`), server-driven timeline authority, client/server batching, adaptive lead, and backward-compatible v1 fallback; Cloudflare Worker + Durable Object implementation (`cloudflare/`) alongside the Python server
- Public server discovery backed by encrypted `syncwatch_servers.json`, with latency sorting, live room counts, favorites, server search, recent servers, IPv4/IPv6 display and support for custom self-hosted server lists

### Compatibility
- Release/version rollout of the 2.6.10 codebase: no protocol, Worker, or server code changes (`server/server.py` and `server host/server.py` remain byte-identical) and no new server requests are introduced

## [2.6.10] - 2026-12-20

### Changed
- Chat tab now shows only user messages and GIFs; all system events (join/leave, ready/not ready, play/pause/seek, file loaded/changed, host and permission changes, chat mute, connection/error notices) are routed to the **Activity** tab
- Server `System` broadcasts and local event logs for the same action (for example a user joining or playback pausing) are deduplicated into a single Activity line
- User messages in Chat are now HTML-escaped so characters like `<` or `&` render literally

### Fixed
- Sync Health panel values (DRIFT, RTT, CLOCK OFFSET, SEQ) now update live instead of appearing frozen:
  - DRIFT refreshes every second while connected and shows `--` when no file is playing/loaded
  - RTT and CLOCK OFFSET display the latest live clock sample from existing heartbeat/PONG traffic (no extra server requests), while sync quality still uses the lowest-RTT estimate
  - SEQ updates from the v2 timeline and the panel refreshes every tick even while paused

### Compatibility
- No protocol, Worker, or server code changes (`server/server.py` and `server host/server.py` remain byte-identical) and no new server requests are introduced

## [2.6.9] - 2026-12-20

### Fixed
- Fixed the brief main-window UI glitch (overlapping/misplaced room cards) seen right before the room window opens: the main-out / room-in transition now fades native `windowOpacity` instead of applying `QGraphicsOpacityEffect` to top-level windows
- Removed the always-visible token/password share bar from the room window; the room token and password now appear only after pressing **Invite** (including for the host/admin)
- Invite dialog now shows exactly one copy button, renamed **Copy Invite Code** (removed the duplicate per-field Copy buttons)
- Invite dialog QR code now opens the SyncWatch GitHub page (`https://github.com/OBITOLZ0X/SyncWatch`) instead of encoding the room token

### Compatibility
- UI-only release: no protocol, Worker, or server code changes (`server/server.py` and `server host/server.py` remain byte-identical) and no new server requests are introduced

## [2.6.8] - 2026-12-20

### Fixed
- Room Settings now applies the selected player (VLC / MPV) and executable paths to the current room immediately: saving with MPV selected installs an `MPVController` right away instead of continuing to launch VLC until the room is reopened
- If a file is already playing when the player changes, the new player is launched with the same file and re-synced; the previous controller is detached and closed quietly
- Room Settings subtitle now states that player and paths apply instantly
- Room Settings accent chips use compact padding so all labels (Emerald, Copper, Mono, Rose) are fully visible

### Compatibility
- UI/settings-only release: no protocol, Worker, or server code changes (`server/server.py` and `server host/server.py` remain byte-identical) and no new server requests are introduced

## [2.6.7] - 2026-12-20

### Fixed
- Removed the stray "S" brand mark from the room window header so the room title sits cleanly at the left
- Fixed clipped text on fixed-height action buttons in the room window: the "Ready All" label no longer loses the descender of its "y" and "Mute All" renders cleanly (`compactAction` padding rule in `ui/styles.py`)

### Compatibility
- Assets/UI-only release: no protocol, Worker, or server code changes (`server/server.py` and `server host/server.py` remain byte-identical) and no new server requests are introduced

## [2.6.6] - 2026-12-19

### Changed
- Redesigned the server-list refresh button: neutral outlined icon button matching the other toolbar controls (instead of a loud solid-blue square) with an accent-tinted hover/pressed state
- Replaced the hand-drawn refresh glyph with a crisp clockwise circular-arrow icon in the shared `make_icon("refresh", …)` line-icon set

### Compatibility
- Assets/UI-only release: no protocol, Worker, or server code changes (`server/server.py` and `server host/server.py` remain byte-identical) and no new server requests are introduced

## [2.6.5] - 2026-12-19

### Fixed
- Restored the normal native window frame with working minimize, maximize, and close buttons, and restored the regular Windows taskbar button for both the main and room windows (reverted the `Qt.Tool` / `ITaskbarList::DeleteTab` approach from 2.6.4)
- Hid the icon and title text in the native Windows title bar only; the in-app brand block in the main window keeps its icon, `SyncWatch` title, and `WATCH TOGETHER` tagline

### Compatibility
- Assets/UI-only release: no protocol, Worker, or server code changes (`server/server.py` and `server host/server.py` remain byte-identical) and no new server requests are introduced

## [2.6.4] - 2026-12-19

### Changed
- Restored the app icon in the main window's top-bar brand block (next to `SyncWatch`)
- Removed the app's taskbar button and title-bar icon: the main and room windows are now Windows tool windows (`ui/win_utils.py` calls `ITaskbarList::DeleteTab` on show so Windows 11 does not re-add a taskbar button), while the native frame is kept for dragging and closing
- The taskbar icon referenced in the first report was the app's taskbar button, not the in-app brand icon

### Compatibility
- Assets/UI-only release: no protocol, Worker, or server code changes (`server/server.py` and `server host/server.py` remain byte-identical) and no new server requests are introduced

## [2.6.3] - 2026-12-19

### Changed
- Added a **Blue** accent theme (dark `#3B82F6` / light `#2563EB`) and made it the default accent on first launch; existing users keep their saved accent
- Removed the app-icon tile from the main window top bar so the brand block shows only the SyncWatch title and tagline

### Compatibility
- Assets/UI-only release: no protocol, Worker, or server code changes (`server/server.py` and `server host/server.py` remain byte-identical) and no new server requests are introduced

## [2.6.2] - 2026-12-19

### Changed
- Adopt the provided dark gradient app icon (play button + sync arrows) across `SyncWatch.ico`, `SyncWatch.png`, `assets/icon*.png`, `assets/icon.ico`, `server/SyncWatch.ico` and `server host/SyncWatch.ico`; this replaces the mono tile used in 2.6.1
- Top-bar brand tile now loads the real app icon (`make_app_icon_pixmap`, resolved from the bundled `SyncWatch.ico`) so the window and GitHub logo match exactly; the in-code mono mark remains only as a fallback when the icon file is missing

### Compatibility
- Assets/UI-only release: no protocol, Worker, or server code changes (`server/server.py` and `server host/server.py` remain byte-identical) and no new server requests are introduced

## [2.6.1] - 2026-12-19

### Changed
- New modern mono (white/black) app icon replacing the old blue icon: the eye + sync-arrows mark is redrawn cleanly in black on a light rounded tile, OpenCode-style, across `SyncWatch.ico`, `SyncWatch.png`, `assets/icon*.png`, `assets/icon.ico`, `server/SyncWatch.ico` and `server host/SyncWatch.ico`
- Top-bar brand tile is now the same mono icon rendered from the shared in-code `QPainter` logo (`ui/icons.py`: `make_logo_image` / `make_logo_pixmap`) instead of an accent-colored "S", so it stays black/white in every theme and accent

### Compatibility
- Assets/UI-only release: no protocol, Worker, or server code changes (`server/server.py` and `server host/server.py` remain byte-identical) and no new server requests are introduced

## [2.6.0] - 2026-12-19

### Added
- Red accent theme (dark `#F87171`, light `#DC2626`) joining emerald, copper, mono and rose — five accent choices in both the Settings view and the new Room Settings dialog
- Room Settings dialog opened from a new gear button in the Room window header (or `Ctrl+,`): switch dark/light theme, change accent color (applied live and persisted immediately; Cancel reverts the preview), choose the default player (VLC / MPV), and set or browse VLC/MPV executable paths; player and path changes are saved to the existing INI settings and used for the next room, and are re-synced into the main window when the room closes

### Changed
- Mono is now the default accent on first launch (existing users keep their saved accent); red added to `ACCENT_THEMES`
- Main screen columns now split the available width 50/50: the servers side and the Room setup + Room invite side get equal widths at the default, minimum and compact sizes
- `ui/icons.py` extracted the in-code `QPainter` icons so the main window, room window and Room Settings dialog share them

### Fixed
- Removed the startup focus ring on the top-bar command palette icon button (`QPushButton#topIconBtn:focus` rule removed)
- Room Settings Cancel / Escape reverts the live theme and accent preview and leaves player/path settings untouched

### Compatibility
- UI-only release: all sync/server behavior is preserved; no protocol, Worker, or server changes (`server/server.py` and `server host/server.py` remain byte-identical) and no new server requests are introduced

## [2.5.0] - 2026-12-19

### Changed
- Main window redesigned into a single screen: Host (Room setup) and Join (Room invite) now sit together in the right column, with server discovery on the left and a persistent top bar (brand, Best Server banner, palette, shortcuts and Settings buttons), so hosting and joining no longer require switching pages
- Best Server banner moved into the top bar and kept visible in every state (shows `Scanning…` / `No live servers right now` when no server is available); the old sidebar Best Server card is removed
- Settings is now a dedicated categorized view opened from the top-bar gear button (or `Ctrl+,` / `Ctrl+3`): Appearance & UI (theme, accent, compact mode, reduced motion, shortcuts), Player & Paths (VLC / MPV selection and executable paths), and GitHub Servers (official list or your own repo/branch/path), each page showing only its relevant settings with a single Save Settings button that returns to the main screen
- Room setup and Room invite cards live in a scrollable right column sized to fit both cards without scrolling at the default window size and scroll cleanly on smaller windows or when recent invites are shown
- Recent invite tokens are shown as up to three compact full-width chips instead of a wrapping row
- New in-code vector icons drawn with `QPainter` (command palette, shortcuts, settings gear, appearance, player, GitHub servers, folder, back, sun/moon, accent swatches) with no external assets or new dependencies; icons re-color with the active theme and accent
- Keyboard shortcuts simplified: `Ctrl+1` focuses Room setup, `Ctrl+2` jumps to the Room invite token, `Ctrl+3` / `Ctrl+,` toggle Settings, and the command palette gained entries for the three Settings categories
- `ui/styles.py` updated with top-bar, room/settings cards, categorized settings navigation, recent-token chips, settings input padding, and compact-mode rules; `pagePane`/`recentTokensBox` transparency uses object-name targeted rules to avoid cascading into child buttons

### Compatibility
- UI-only release: all server scanning, favorites, search, host/join validation, recent tokens, theme/accent, command palette, shortcuts and room lifecycle behaviour is preserved
- No protocol, Worker, or server changes: `server/server.py` and `server host/server.py` remain byte-identical, and no new server requests are introduced

## [2.4.0] - 2026-12-18

### Added
- Obsidian Emerald redesign of the main window and room window: near-black neutral surfaces with an emerald accent (plus copper, mono, and rose accent themes), amber host accent, and coral error states; the light theme is retained
- Sidebar navigation in the main window (Host / Join / Settings) with brand mark, Best Server card, and command palette button
- Modern server cards with country badge, masked address, live ping, quality tag, rooms pill, favorite star, and ping sparkline; labels elide and secondary details collapse responsively so cards never clip at narrow widths
- Best Server banner and sidebar card computed locally from existing scan results
- Favorites filter, server search, and recently used servers / join tokens saved in the existing local settings file
- Command palette (`Ctrl+K`) for jumping to pages, servers, and room actions, plus a keyboard shortcuts overlay (`F1`) in the main window and room window
- Room top bar with host/guest pill, connection pill, invite button, and token/password share row with copy and show/hide controls
- Invite sheet with a real, scannable QR code (local byte-mode encoder, EC level M, versions 1–10), copyable token/password, and share text
- Participants panel with a Sync Health card (drift, RTT, clock offset, timeline seq/protocol, quality state) fed only by existing telemetry and local drift checks
- Chat / Activity tabs with a local-only activity feed (joins, ready changes, host changes, play/pause/seek, file loads, errors) and toast notifications
- Drag-and-drop media loading anywhere in the room window with a full-window drop overlay
- Appearance settings: dark/light theme, four accent themes, compact mode, reduced motion, and shortcuts reference
- Session summary dialog shown after leaving a room (duration, average/max drift, disconnects, users, ready toggles, protocol, message counts), computed locally
- Short motion: fades, hover lifts, toast slide-ins, and pulses, automatically disabled by Reduced Motion

### Changed
- `ui/styles.py` rebuilt around theme/accent tokens with QSS for sidebar, server cards, room panels, dialogs, palette, invite QR, toasts, drop overlay, and compact mode; all legacy palette constants remain importable
- `ui/widgets.py` extended with reusable local components (LocalStore, ToastManager, ElidedLabel, SparklineWidget, SyncHealthPanel, QR encoder + InviteDialog, CommandPalette, ShortcutsOverlay, SessionSummaryDialog)
- `ui/main_window.py` and `ui/room_window.py` rebuilt on the new components while preserving every existing flow and handler (host/join/settings, room lifecycle, v1/v2 timeline sync, chat, permissions, kick, host transfer)
- Room window keeps its fade-out and cross-dissolve lifecycle; the session summary is emitted before `closed`

### Compatibility
- No protocol, Worker, or server changes: `server/server.py` and `server host/server.py` remain byte-identical, and no new server requests are introduced
- Legacy servers/clients and the v1 fallback path are unchanged; the existing INI settings file is reused for UI preferences

## [2.3.1] - 2026-12-18

### Fixed
- Ready toggle reliability: toggling Ready on/off/on/off now always ends paused on every client (VLC, MPV, and the room window). Pending seek verification and stale player status/seek replies can no longer override a newer pause state; paused seeks pause immediately; scheduled playback is cancelled and local pause is enforced whenever any user is not ready; stale `all_ready` or `playing` timeline updates are ignored while someone is not ready
- Outgoing queue coalescing now replaces only consecutive tail `sync` / `pong` entries in the Python server and Cloudflare Worker, preserving causal order of `sync` relative to `all_ready`, `user_update`, and chat events so a newer pause cannot be delivered before an older all-ready/join update

## [2.3.0] - 2026-12-18

### Added
- Sync protocol v2 (backward-compatible, additive fields): servers advertise `proto=2` and capabilities `clock`, `sched`, `batch` in `welcome` and `room_count_response`; legacy clients and servers keep working in v1 compatibility mode
- Clock synchronization without extra requests: existing JOIN and 1-second heartbeat messages carry `client_ts` / `rtt_ms`, and `welcome` / `pong` echo them with `server_ts`; the client picks the lowest-RTT sample from the last 8 to set its clock offset
- Scheduled synchronized playback: `sync` now includes `server_ts`, monotonic `seq`, `paused`, `set_by`, `play_at`, and anchored `position`; the server computes an adaptive lead (`120–650 ms`) when playback starts, clients pre-seek while paused and unpause exactly at `play_at`
- Server-driven timeline authority: host play/pause/seek and all-ready auto-start emit scheduled SYNC; v2 clients also receive the authoritative echo of their own action; non-host heartbeats never overwrite the timeline and only trigger drift correction when the server timeline has drifted
- Client→server batching: events sent within ~15 ms are merged into one `batch` frame; heartbeat `client_ts` is re-stamped at flush time so RTT measurements stay accurate
- Server→client batching and slow-client coalescing for v2 clients: bursts within ~20 ms are merged into one `batch` frame, and stale queued `sync` / `pong` messages are coalesced; legacy clients still receive raw frames only
- Non-blocking per-client writer queues in the Python server (bounded queues, send timeout) so one slow socket cannot stall the room or other broadcasts
- Event-driven MPV controller and non-blocking VLC controller: cross-thread property updates, persistent HTTP connection and worker thread for VLC polling/commands, extrapolated position, async seek verification, soft playback-rate drift correction with hard-seek fallback, and playback rate reset
- Room window timeline coalescing (latest `seq` wins), scheduled-play timer, local soft drift correction (rate ±5%, hard seek above 1.5 s), heartbeat suppression during sync/safety windows, and a diagnostics tooltip (`Protocol`, caps, clock RTT, sync `seq`, batches, dropped frames)
- Real WebSocket round-trip latency for server scanning: `ping_ms` is measured around the existing `room_count_request` → `room_count_response` exchange on the same connection (no extra requests), and is used for sorting in sequential and parallel scans

### Changed
- Python server and Cloudflare Worker protocol v2 parity: incoming `batch` envelopes, `pong` clock replies, v2 actor SYNC echo, adaptive scheduling and drift correction; Worker remains a single global Durable Object with no additional incoming requests
- Client User-Agent updated to `SyncWatch/2.3`

### Fixed
- Python server message constants now include `ready_all` / `unready_all` so host bulk-ready actions no longer fail at runtime

### Compatibility
- Legacy clients connecting to v2 servers receive the original raw message shapes and are excluded from sender SYNC as before; v2 clients automatically fall back to legacy behavior on servers that do not advertise `sched` / `batch` / `clock` (including the old deployed France Worker)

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
