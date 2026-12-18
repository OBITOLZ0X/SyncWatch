"""
SyncWatch - VLC media player controller via HTTP/JSON interface.

Launches VLC with its built-in HTTP interface enabled, then controls
playback (play, pause, seek, load file) and monitors state changes
through periodic polling.  OSD messages are delivered through a
shared text file read by the companion Lua script.  GIF images are
displayed inside VLC's video via the logo sub-filter, controlled
through VLC's RC (telnet) interface.
"""
import base64
import http.client
import json
import logging
import os
import queue
import random
import shutil
import socket
import subprocess
import sys
import threading
import time
from typing import Optional
from urllib.parse import quote

from PySide6.QtCore import QObject, QTimer, Signal, Qt
from PySide6.QtGui import QImage

from .paths import get_osd_path, get_gif_frame_dir

log = logging.getLogger(__name__)

_LOGO_MAX_DIM = 180      # max gif width/height for the logo overlay


class _VLCIO(threading.Thread):
    """Dedicated HTTP worker for VLC's status.json interface.

    All blocking HTTP work (polling + control commands) happens here, never on
    the Qt main thread.  A persistent ``HTTPConnection`` is reused whenever
    VLC keeps the connection alive; results are delivered back through Qt
    signals which are queued onto the main thread automatically.
    """

    def __init__(self, port: int, auth: str, on_status, on_response,
                 poll_interval_s: float):
        super().__init__(daemon=True, name="syncwatch-vlc-io")
        self._port = port
        self._auth = auth
        self._on_status = on_status
        self._on_response = on_response
        self._poll_interval_s = poll_interval_s
        self._cond = threading.Condition()
        self._commands = queue.Queue()
        self._stop = False
        self._polling = False
        self._conn: Optional[http.client.HTTPConnection] = None
        self._last_poll = 0.0

    # -- called from the Qt thread -------------------------------------------
    def submit(self, request_id: int, params: str):
        self._commands.put((request_id, params))
        with self._cond:
            self._cond.notify_all()

    def start_polling(self):
        with self._cond:
            self._polling = True
            self._last_poll = 0.0
            self._cond.notify_all()

    def stop_polling(self):
        with self._cond:
            self._polling = False
            self._cond.notify_all()

    def stop(self):
        with self._cond:
            self._stop = True
            self._cond.notify_all()
        self._commands.put(None)

    # -- worker thread -------------------------------------------------------
    def _close_conn(self):
        if self._conn is not None:
            try:
                self._conn.close()
            except Exception:
                pass
            self._conn = None

    def _fetch(self, params: str = ""):
        """Blocking GET on this worker thread only. Returns dict or None."""
        path = "/requests/status.json"
        if params:
            path += "?" + params
        headers = {"Authorization": self._auth, "Connection": "keep-alive"}
        for attempt in range(2):
            try:
                if self._conn is None:
                    self._conn = http.client.HTTPConnection(
                        "127.0.0.1", self._port, timeout=1.2
                    )
                self._conn.request("GET", path, headers=headers)
                resp = self._conn.getresponse()
                body = resp.read()
                if resp.will_close or (resp.getheader("Connection") or "").lower() == "close":
                    self._close_conn()
                if resp.status != 200:
                    return None
                return json.loads(body.decode("utf-8", errors="replace"))
            except Exception as exc:
                self._close_conn()
                if attempt == 1:
                    log.debug("VLC HTTP request failed: %s", exc)
                    return None
        return None

    def run(self):
        while True:
            with self._cond:
                while (not self._stop and self._commands.empty() and
                       (not self._polling or
                        (time.monotonic() - self._last_poll) < self._poll_interval_s)):
                    if not self._polling:
                        self._cond.wait(0.5)
                    else:
                        wait = self._poll_interval_s - (time.monotonic() - self._last_poll)
                        self._cond.wait(max(0.005, wait))
                if self._stop:
                    break
                poll_due = (
                    self._polling and self._commands.empty() and
                    (time.monotonic() - self._last_poll) >= self._poll_interval_s
                )
                if poll_due:
                    self._last_poll = time.monotonic()

            # Commands take priority so user actions are never stuck behind polls.
            try:
                item = self._commands.get_nowait()
            except queue.Empty:
                item = None

            if item is None:
                if poll_due:
                    status = self._fetch("")
                    if not self._stop:
                        self._on_status.emit(status)
                continue

            if item[0] is None:  # stop sentinel
                break
            req_id, params = item
            status = self._fetch(params)
            if not self._stop:
                self._on_response.emit(req_id, status)
        self._close_conn()


class VLCController(QObject):
    """Controls VLC media player through its built-in HTTP/JSON API."""

    # ── Signals ───────────────────────────────────────────
    file_changed = Signal(str, int, float)   # name, size, duration
    state_changed = Signal(bool, float)      # paused, position
    vlc_closed = Signal()
    vlc_ready = Signal()

    # Internal: queued from the VLC HTTP worker thread onto the Qt thread
    _io_status = Signal(object)
    _io_response = Signal(int, object)

    POLL_MS = 100

    def __init__(self, vlc_path: Optional[str] = None, parent=None):
        super().__init__(parent)
        self._vlc_path = vlc_path or self._find_vlc()
        self._process: Optional[subprocess.Popen] = None
        self._port = random.randint(9100, 9899)
        self._rc_port = random.randint(9900, 9999)
        self._password = "syncwatch"
        self._auth = "Basic " + base64.b64encode(
            f":{self._password}".encode()
        ).decode()

        # Playback state
        self._file_name = ""
        self._file_path = ""
        self._file_size = 0
        self._duration = 0.0
        self._position = 0.0
        self._position_time = time.monotonic()
        self._rate = 1.0
        self._paused = True
        self._connected = False
        self._suppress = False
        self._initial_file: Optional[str] = None   # file passed on launch
        self._connect_attempts = 0
        self._io: Optional[_VLCIO] = None
        self._req_seq = 0
        self._pending_callbacks: dict = {}
        self._seek_gen = 0
        # Monotonic counter bumped on every explicit pause/resume request.
        # Pending seek/status replies must never override a newer pause state.
        self._pause_epoch = 0
        self._seek_pause_epoch = 0

        # Command queue: prevents overlapping VLC commands
        self._cmd_queue: list = []    # [(command_type, args), ...]
        self._cmd_busy = False        # True while a command is being executed

        # OSD temp file (read by the Lua intf script inside VLC)
        self._osd_path = get_osd_path()

        # OSD — persistent + temporary text messages via Lua file
        self._osd_persistent: dict = {}      # key -> text (always shown)
        self._osd_temp: list = []             # [(text, expiry_timestamp), ...]
        self._osd_tick_timer = QTimer(self)
        self._osd_tick_timer.setInterval(500)
        self._osd_tick_timer.timeout.connect(self._osd_tick)

        # VLC RC (telnet) interface for logo sub-filter control
        self._rc_sock: Optional[socket.socket] = None

        # GIF-on-video via VLC logo sub-filter
        self._gif_frame_dir = get_gif_frame_dir()
        self._logo_clear_timer = QTimer(self)
        self._logo_clear_timer.setSingleShot(True)
        self._logo_clear_timer.timeout.connect(self._clear_logo)

        # Process watchdog + cross-thread I/O signals
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._check_process)
        self._io_status.connect(self._on_poll_status)
        self._io_response.connect(self._on_io_response)

    # ── VLC Discovery ─────────────────────────────────────

    @staticmethod
    def _find_vlc() -> str:
        """Auto-detect VLC executable on the current platform."""
        if sys.platform == "win32":
            for var in ("PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432"):
                base = os.environ.get(var, "")
                if base:
                    p = os.path.join(base, "VideoLAN", "VLC", "vlc.exe")
                    if os.path.isfile(p):
                        return p
        elif sys.platform == "darwin":
            p = "/Applications/VLC.app/Contents/MacOS/VLC"
            if os.path.isfile(p):
                return p
        else:
            for p in ("/usr/bin/vlc", "/usr/local/bin/vlc", "/snap/bin/vlc"):
                if os.path.isfile(p):
                    return p
        return ""

    # ── Lua OSD Script Installation ───────────────────────

    @staticmethod
    def _resource_path(*parts) -> str:
        """Resolve a resource path, works both in dev and PyInstaller bundle."""
        if getattr(sys, "frozen", False):
            base = sys._MEIPASS
        else:
            base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        return os.path.join(base, *parts)

    def _install_lua(self) -> bool:
        """Copy the SyncWatch OSD Lua script into VLC's user intf directory."""
        src = self._resource_path("resources", "syncwatch_osd.lua")
        if not os.path.isfile(src):
            return False

        if sys.platform == "win32":
            dst_dir = os.path.join(
                os.environ.get("APPDATA", ""), "vlc", "lua", "intf"
            )
        elif sys.platform == "darwin":
            dst_dir = os.path.expanduser(
                "~/Library/Application Support/org.videolan.vlc/lua/intf"
            )
        else:
            dst_dir = os.path.expanduser("~/.local/share/vlc/lua/intf")

        try:
            os.makedirs(dst_dir, exist_ok=True)
            shutil.copy2(src, os.path.join(dst_dir, "syncwatch_osd.lua"))
            return True
        except Exception as exc:
            log.warning("Lua OSD script install failed: %s", exc)
            return False

    # ── Launch / Close ────────────────────────────────────

    def launch(self, file_path=None) -> bool:
        """Start VLC with the HTTP control interface enabled."""
        if not self._vlc_path:
            log.error("VLC executable not found")
            return False

        lua_ok = self._install_lua()

        # VLC's HTTP API needs the lua/http source directory
        http_src = os.path.join(os.path.dirname(self._vlc_path), "lua", "http")

        env = os.environ.copy()
        env["SYNCWATCH_OSD_FILE"] = self._osd_path

        # Create a tiny transparent PNG so the logo sub-filter
        # initialises properly (empty --logo-file prevents loading).
        blank_logo = self._create_blank_logo()

        args = [
            self._vlc_path,
            "--extraintf", "http:rc",
            "--http-host", "127.0.0.1",
            "--http-port", str(self._port),
            "--http-password", self._password,
            "--rc-host", f"127.0.0.1:{self._rc_port}",
            "--rc-quiet",
            # Logo sub-filter for GIF display on video
            "--sub-source=logo",
            f"--logo-file={blank_logo}",
            "--logo-position=9",
            "--logo-opacity=0",
            "--logo-repeat=-1",
            "--no-video-title-show",
            "--no-qt-privacy-ask",
            "--no-random",
            "--no-loop",
            "--no-repeat",
            "--start-paused",
        ]

        if os.path.isdir(http_src):
            args += ["--http-src", http_src]

        if lua_ok:
            args += ["--control", "luaintf", "--lua-intf", "syncwatch_osd"]

        if file_path:
            file_path = os.path.normpath(file_path)
            self._initial_file = file_path
            self._file_path = file_path
            self._file_size = os.path.getsize(file_path) if os.path.isfile(file_path) else 0
            self._file_name = os.path.basename(file_path)
            args.append(file_path)
            log.info("VLC launch with file: %s (exists=%s, size=%d)",
                     file_path, os.path.isfile(file_path), self._file_size)

        try:
            kw = {
                "env": env,
                "stdout": subprocess.DEVNULL,
                "stderr": subprocess.DEVNULL,
            }
            if sys.platform == "win32":
                kw["creationflags"] = subprocess.CREATE_NO_WINDOW
            self._process = subprocess.Popen(args, **kw)
            log.info(
                "VLC started (pid=%d, http=%d, rc=%d, logo=%s)",
                self._process.pid, self._port, self._rc_port, blank_logo,
            )
            # Start the off-thread HTTP worker, then probe VLC asynchronously.
            if self._io is not None:
                try:
                    self._io.stop()
                    self._io.join(timeout=1.0)
                except Exception:
                    pass
            self._pending_callbacks.clear()
            self._connect_attempts = 0
            self._osd_persistent.clear()
            self._osd_temp.clear()
            self._io = _VLCIO(
                self._port, self._auth,
                on_status=self._io_status,
                on_response=self._io_response,
                poll_interval_s=self.POLL_MS / 1000.0,
            )
            self._io.start()
            QTimer.singleShot(2000, self._try_connect)
            return True
        except Exception as exc:
            log.error("Failed to start VLC: %s", exc)
            return False

    # ── Connection Handshake (async, via the HTTP worker) ──

    def _try_connect(self):
        self._connect_attempts += 1
        log.info("VLC connection attempt %d ...", self._connect_attempts)
        if not self._io:
            return
        self._request_async("", self._on_connect_probe)

    def _on_connect_probe(self, status):
        if self._connected or not self._io:
            return
        if status:
            self._connected = True
            self._osd_tick_timer.start()
            QTimer.singleShot(1000, self._rc_connect)
            log.info("VLC HTTP connected on attempt %d", self._connect_attempts)
            if self._initial_file:
                self._suppress = True
                self._duration = float(status.get("length", 0))
                QTimer.singleShot(500, self._force_pause_initial)
                QTimer.singleShot(2500, self._enable_events)
                self._initial_file = None
            self._apply_status(status, force=True)
            self._io.start_polling()
            self._timer.start(500)  # process watchdog only; polling is off-thread
            self.vlc_ready.emit()
        elif self._connect_attempts < 15:
            QTimer.singleShot(2000, self._try_connect)
        else:
            log.error("VLC HTTP interface did not respond after %d attempts",
                      self._connect_attempts)

    def _force_pause_initial(self):
        """Force VLC to pause right after connecting (initial file load)."""
        def _cb(s):
            if s and s.get("state") == "playing":
                self._request_async("command=pl_pause")
            self._paused = True
            self._position_time = time.monotonic()
        self._request_async("", _cb)

    def close(self):
        """Terminate VLC and clean up resources."""
        self._timer.stop()
        self._osd_tick_timer.stop()
        self._logo_clear_timer.stop()
        self._connected = False
        self._pending_callbacks.clear()
        self._cmd_queue.clear()
        self._cmd_busy = False
        io = self._io
        self._io = None
        if io is not None:
            io.stop()
            try:
                io.join(timeout=1.5)
            except Exception:
                pass
        self._rc_disconnect()
        if self._process:
            try:
                self._process.terminate()
                self._process.wait(timeout=5)
            except Exception:
                try:
                    self._process.kill()
                except Exception:
                    pass
            self._process = None
        try:
            os.remove(self._osd_path)
        except OSError:
            pass
        try:
            shutil.rmtree(self._gif_frame_dir, ignore_errors=True)
        except Exception:
            pass

    # ── Async HTTP helper (worker thread round-trip) ──────

    def _request_async(self, params: str = "", callback=None) -> int:
        """Submit an HTTP request to the VLC worker; *callback(status)* runs
        on the Qt thread when the response arrives."""
        io = self._io
        if io is None:
            return 0
        self._req_seq += 1
        req_id = self._req_seq
        if callback is not None:
            self._pending_callbacks[req_id] = callback
        io.submit(req_id, params)
        return req_id

    def _on_io_response(self, req_id: int, status):
        cb = self._pending_callbacks.pop(req_id, None)
        if cb is not None:
            try:
                cb(status)
            except Exception as exc:
                log.debug("VLC response callback failed: %s", exc)

    # ── Process watchdog + status handling ────────────────

    def _check_process(self):
        if self._process and self._process.poll() is not None:
            self._connected = False
            self._timer.stop()
            if self._io:
                self._io.stop_polling()
            self.vlc_closed.emit()

    def _on_poll_status(self, status):
        if self._connected and status:
            self._apply_status(status)

    def _apply_status(self, status: dict, force: bool = False):
        state = status.get("state", "stopped")
        paused = state != "playing"
        position = float(status.get("time", 0) or 0)
        duration = float(status.get("length", 0) or 0)
        try:
            rate = float(status.get("rate", 1.0) or 1.0)
        except (TypeError, ValueError):
            rate = 1.0
        if rate <= 0:
            rate = 1.0

        # Expected position at this moment, extrapolated from the previous
        # anchor, to distinguish normal progress from a manual seek.
        old_expected = self.position

        # Extract filename from VLC metadata
        meta = (
            status.get("information", {})
            .get("category", {})
            .get("meta", {})
        )
        filename = meta.get("filename", "")

        if filename and filename != self._file_name:
            old_name = self._file_name
            self._file_name = filename
            self._duration = duration
            log.info("VLC file changed: '%s' -> '%s'", old_name, filename)
            self.file_changed.emit(filename, self._file_size, duration)

        self._duration = duration
        self._rate = rate
        self._position = position
        self._position_time = time.monotonic()

        if not self._suppress:
            old_paused = self._paused
            self._paused = paused
            if force or paused != old_paused or abs(position - old_expected) > 5.0:
                self.state_changed.emit(paused, position)
        else:
            self._paused = paused

    # ── Playback Controls ─────────────────────────────────

    def _apply_pause_from_status(self, paused: bool, s, epoch: int = None):
        """Update local pause state (and toggle VLC only if needed) using an
        already-fetched status dict so no extra round-trip is required."""
        now = time.monotonic()
        if s is not None:
            pos = float(s.get("time", self._position) or 0)
            self._position = pos
            self._position_time = now
            if epoch is None or epoch == self._pause_epoch:
                self._paused = s.get("state", "") != "playing"
        if epoch is not None and epoch != self._pause_epoch:
            # A newer explicit pause/resume request superseded this reply.
            return
        if paused != self._paused:
            self._request_async("command=pl_pause")
        self._paused = paused
        self._position_time = now

    def set_paused(self, paused: bool):
        """Set the pause state in VLC, toggling only if needed."""
        paused = bool(paused)
        self._pause_epoch += 1
        epoch = self._pause_epoch
        self._paused = paused
        self._position_time = time.monotonic()
        self._request_async(
            "", lambda s: self._apply_pause_from_status(paused, s, epoch)
        )

    def set_position(self, seconds: float):
        """Seek VLC to *seconds*. Skips if already close enough."""
        if abs(self.position - seconds) < 0.3:
            return
        self._suppress = True
        self._request_async(f"command=seek&val={float(seconds):.3f}")
        self._position = float(seconds)
        self._position_time = time.monotonic()
        QTimer.singleShot(350, self._enable_events)

    def set_rate(self, rate: float):
        """Change playback rate without touching the pause state."""
        try:
            rate = max(0.25, min(4.0, float(rate)))
        except (TypeError, ValueError):
            return
        if abs(rate - self._rate) < 0.005:
            return
        # Re-anchor local timeline before changing speed.
        self._position = self.position
        self._position_time = time.monotonic()
        self._rate = rate
        self._request_async(f"command=rate&val={rate:.3f}")

    # ── Queued Command System ─────────────────────────────

    def seek_to(self, seconds: float, paused: bool):
        """Queue a seek+pause command. Commands execute sequentially."""
        # Replace any pending seek_to in queue (only latest matters)
        self._cmd_queue = [
            cmd for cmd in self._cmd_queue if cmd[0] != "seek_to"
        ]
        self._cmd_queue.append(
            ("seek_to", float(seconds), bool(paused), self._pause_epoch)
        )
        self._process_queue()

    def queue_pause(self, paused: bool):
        """Queue a pause command. Commands execute sequentially."""
        # Replace any pending pause in queue
        paused = bool(paused)
        self._cmd_queue = [
            cmd for cmd in self._cmd_queue if cmd[0] != "pause"
        ]
        self._cmd_queue.append(("pause", paused))
        self._process_queue()

    def _process_queue(self):
        """Process the next command in queue if not busy."""
        if self._cmd_busy or not self._cmd_queue:
            return

        self._cmd_busy = True
        cmd = self._cmd_queue.pop(0)

        if cmd[0] == "seek_to":
            _, seconds, paused, pause_epoch = cmd
            self._exec_seek_to(seconds, paused, pause_epoch)
        elif cmd[0] == "pause":
            _, paused = cmd
            self.set_paused(paused)
            self._cmd_done()

    def _finish_seek_pause(self, status=None):
        """Apply the seek's final pause state unless a newer explicit
        pause/resume request arrived while the seek was in flight."""
        if getattr(self, "_seek_pause_epoch", -1) != self._pause_epoch:
            return
        paused = bool(getattr(self, "_seek_paused", True))
        if status is not None:
            self._apply_pause_from_status(paused, status, self._pause_epoch)
        else:
            self.set_paused(paused)

    def _exec_seek_to(self, seconds: float, paused: bool, pause_epoch: int = -1):
        """Execute a seek+pause with verification. Retries until VLC confirms position."""
        self._seek_gen = getattr(self, "_seek_gen", 0) + 1
        gen = self._seek_gen
        # A newer explicit pause/resume overrides the seek's queued state.
        if pause_epoch != self._pause_epoch:
            paused = self._paused
        paused = bool(paused)
        needs_seek = abs(self.position - seconds) > 0.5
        if needs_seek:
            # Pausing must happen immediately — never leave video running
            # while a seek is being verified/retried.
            if paused:
                self.set_paused(True)
            self._suppress = True
            self._request_async(f"command=seek&val={float(seconds):.3f}")
            self._position = seconds
            self._position_time = time.monotonic()
            self._seek_target = seconds
            self._seek_paused = paused
            self._seek_pause_epoch = self._pause_epoch
            self._seek_retries = 0
            QTimer.singleShot(300, lambda: self._verify_seek(gen))
        else:
            self.set_paused(paused)
            self._cmd_done()

    def _verify_seek(self, gen: int):
        """Ask VLC for its current position and verify the seek target."""
        if gen != getattr(self, "_seek_gen", 0):
            return
        target = getattr(self, "_seek_target", 0.0)
        self._request_async(
            "", lambda s: self._on_verify_seek(gen, s, target)
        )

    def _on_verify_seek(self, gen: int, s, target: float):
        if gen != getattr(self, "_seek_gen", 0):
            return
        self._seek_retries += 1
        if s:
            pos = float(s.get("time", 0) or 0)
            if abs(pos - target) < 3.0:
                self._position = pos
                self._position_time = time.monotonic()
                self._suppress = False
                self._finish_seek_pause(s)
                self._cmd_done()
                return
            if abs(pos - target) > 20.0 and self._seek_retries >= 2:
                log.info("Seek verify: user overrode seek (at %.1f, target %.1f) — accepting", pos, target)
                self._position = pos
                self._position_time = time.monotonic()
                self._suppress = False
                self._finish_seek_pause(s)
                self._cmd_done()
                return
            if self._seek_retries < 6:
                log.info("Seek verify: at %.1f, target %.1f — retry %d",
                         pos, target, self._seek_retries)
                self._request_async(f"command=seek&val={float(target):.3f}")
                QTimer.singleShot(300, lambda: self._verify_seek(gen))
                return

        # Fallback: max retries reached or HTTP failed
        log.warning("Seek verify: giving up after %d retries", self._seek_retries)
        self._suppress = False
        self._finish_seek_pause()
        self._cmd_done()

    def _apply_pending_pause(self):
        """Legacy: no longer used (replaced by _verify_seek)."""
        pass

    def _cmd_done(self):
        """Mark current command as done and process next."""
        self._cmd_busy = False
        self._process_queue()

    def _enable_events(self):
        self._suppress = False

    def load_file(self, file_path: str) -> bool:
        """Load a media file into VLC and pause it at the beginning."""
        file_path = os.path.normpath(file_path)
        if not os.path.isfile(file_path):
            log.error("load_file: file not found: %s", file_path)
            return False

        self._file_path = file_path
        self._file_size = os.path.getsize(file_path)
        old_name = self._file_name
        self._file_name = os.path.basename(file_path)

        # Use file:/// URI for reliable cross-platform loading
        uri = "file:///" + file_path.replace("\\", "/")
        encoded = quote(uri, safe=":/%")
        log.info("load_file: sending in_play input=%s", encoded)
        self._suppress = True
        self._request_async(f"command=in_play&input={encoded}")

        # Pause after VLC has had time to open the file
        QTimer.singleShot(1000, self._pause_after_load)
        QTimer.singleShot(2000, self._enable_events)
        return True

    def _pause_after_load(self):
        """Ensure video is paused at the start after loading."""
        self.set_paused(True)

    # ── OSD (text via Lua file, native VLC rendering) ─────────

    def show_osd(self, message: str, duration: float = 7.0):
        """Add a temporary OSD notification (via Lua text file)."""
        self.osd_push(message, duration)

    def osd_push(self, message: str, duration: float = 7.0):
        """Add a temporary OSD message that auto-expires after *duration* s."""
        self._osd_temp.insert(0, (message, time.time() + duration))
        self._osd_temp = self._osd_temp[:6]
        self._osd_write()

    def osd_set(self, key: str, text: str):
        """Set / update a persistent OSD entry by key (stays until cleared)."""
        self._osd_persistent[key] = text
        self._osd_write()

    def osd_clear(self, key: str):
        """Remove a persistent OSD entry by key."""
        if key in self._osd_persistent:
            del self._osd_persistent[key]
            self._osd_write()

    def osd_clear_all(self):
        """Wipe every OSD message."""
        self._osd_persistent.clear()
        self._osd_temp.clear()
        self._osd_write()

    def _osd_tick(self):
        """Periodic cleanup of expired temporary messages."""
        now = time.time()
        before = len(self._osd_temp)
        self._osd_temp = [(t, exp) for t, exp in self._osd_temp if exp > now]
        if len(self._osd_temp) != before:
            self._osd_write()

    def _osd_write(self):
        """Combine all active OSD messages and write to the temp file."""
        now = time.time()
        self._osd_temp = [(t, exp) for t, exp in self._osd_temp if exp > now]

        lines = []
        for text, _ in self._osd_temp:
            lines.append(text)
        if self._osd_temp and self._osd_persistent:
            lines.append("---")
        for text in self._osd_persistent.values():
            lines.append(text)

        try:
            with open(self._osd_path, "w", encoding="utf-8") as fh:
                fh.write("\n".join(lines))
        except Exception:
            pass

    # ── Read-only Properties ──────────────────────────────

    @property
    def file_name(self) -> str:
        return self._file_name

    @property
    def file_path(self) -> str:
        return self._file_path

    @property
    def file_size(self) -> int:
        return self._file_size

    @property
    def duration(self) -> float:
        return self._duration

    @property
    def position(self) -> float:
        if self._paused or not self._connected:
            return self._position
        elapsed = max(0.0, time.monotonic() - self._position_time)
        pos = self._position + elapsed * self._rate
        if self._duration > 0:
            pos = min(pos, self._duration)
        return pos

    @property
    def paused(self) -> bool:
        return self._paused

    @property
    def connected(self) -> bool:
        return self._connected

    @property
    def vlc_path(self) -> str:
        return self._vlc_path

    # ── GIF on Video (VLC logo sub-filter via RC interface) ──

    def _create_blank_logo(self) -> str:
        """Create a tiny transparent PNG so the logo filter initialises."""
        os.makedirs(self._gif_frame_dir, exist_ok=True)
        blank = os.path.join(self._gif_frame_dir, "_blank.png")
        if not os.path.isfile(blank):
            img = QImage(1, 1, QImage.Format_ARGB32)
            img.fill(Qt.transparent)
            img.save(blank, "PNG")
        return blank.replace("\\", "/")

    def show_gif_on_video(self, gif_path: str, duration: float = 10.0,
                          username: str = ""):
        """Display a GIF on VLC's video using the logo sub-filter."""
        if not self._process:
            return

        logo_path = self._prepare_logo(gif_path)
        if not logo_path:
            log.warning("GIF frame extraction failed for %s", gif_path)
            return

        log.info("Sending logo-file to VLC RC: %s", logo_path)
        # Ensure RC is connected before sending logo commands
        if not self._rc_sock:
            self._rc_connect()
        if not self._rc_sock:
            log.warning("Cannot show GIF on video: RC not connected")
            return

        # Show the GIF via VLC's logo sub-filter (single PNG frame)
        self._rc_send(f"logo-file {logo_path}")
        self._rc_send("logo-position 9")
        self._rc_send("logo-opacity 255")

        # Auto-hide after duration
        self._logo_clear_timer.stop()
        self._logo_clear_timer.start(int(duration * 1000))

    def _prepare_logo(self, gif_path: str) -> str:
        """Extract the first frame of a GIF as a PNG for the logo sub-filter.

        Uses QImage for reliable single-frame extraction (works with all
        GIF types including animated ones where QMovie.frameCount() == -1).
        Returns a file path with forward slashes for VLC RC.
        """
        try:
            img = QImage(gif_path)
            if img.isNull():
                return ""
            if img.width() > _LOGO_MAX_DIM or img.height() > _LOGO_MAX_DIM:
                img = img.scaled(
                    _LOGO_MAX_DIM, _LOGO_MAX_DIM,
                    Qt.KeepAspectRatio, Qt.SmoothTransformation,
                )
            os.makedirs(self._gif_frame_dir, exist_ok=True)
            out = os.path.join(self._gif_frame_dir, "logo.png")
            img.save(out, "PNG")
            return out.replace("\\", "/")
        except Exception as exc:
            log.warning("Logo frame extraction failed: %s", exc)
            return ""

    def _clear_logo(self):
        """Hide the logo overlay in VLC."""
        self._rc_send("logo-opacity 0")

    # ── VLC RC (telnet) Interface ─────────────────────────

    def _rc_connect(self):
        """Establish a persistent TCP connection to VLC's RC interface."""
        if self._rc_sock:
            return
        for attempt in range(3):
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                sock.settimeout(3.0)
                sock.connect(("127.0.0.1", self._rc_port))
                # Drain the initial VLC banner / prompt
                try:
                    sock.recv(4096)
                except socket.timeout:
                    pass
                sock.settimeout(1.0)
                self._rc_sock = sock
                log.info("VLC RC connected on port %d (attempt %d)",
                         self._rc_port, attempt + 1)
                return
            except Exception as exc:
                log.debug("VLC RC connection attempt %d failed: %s",
                          attempt + 1, exc)
                time.sleep(0.5)
        log.warning("VLC RC connection failed after 3 attempts on port %d",
                     self._rc_port)

    def _rc_disconnect(self):
        """Close the RC socket."""
        if self._rc_sock:
            try:
                self._rc_sock.close()
            except Exception:
                pass
            self._rc_sock = None

    def _rc_send(self, command: str):
        """Send a command to VLC's RC interface. Reconnects on failure."""
        if not self._rc_sock:
            self._rc_connect()
        if not self._rc_sock:
            log.warning("RC send failed: no connection — cmd=%s", command[:80])
            return
        try:
            self._rc_sock.sendall(f"{command}\n".encode("utf-8"))
            log.debug("RC sent: %s", command[:120])
            # Drain any response
            try:
                self._rc_sock.recv(4096)
            except socket.timeout:
                pass
        except Exception:
            log.debug("RC send failed, reconnecting")
            self._rc_disconnect()
            self._rc_connect()
            if self._rc_sock:
                try:
                    self._rc_sock.sendall(f"{command}\n".encode("utf-8"))
                    try:
                        self._rc_sock.recv(4096)
                    except socket.timeout:
                        pass
                except Exception:
                    pass
