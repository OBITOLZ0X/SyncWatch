"""
SyncWatch Server - Multi-room public sync server.

Usage:
    python server.py [--port PORT] [--repo OWNER/REPO] [--github-token TOKEN]

The server registers itself in a server-list JSON file in your own GitHub
repository so SyncWatch clients configured with the same repository/branch/
path can discover it. Configure it with environment variables (or .env):

    SYNCWATCH_GITHUB_REPO     your GitHub repository, e.g. owner/repo
    SYNCWATCH_GITHUB_PATH     JSON file path (default: syncwatch_servers.json)
    SYNCWATCH_GITHUB_BRANCH   branch name (default: main)
    SYNCWATCH_GITHUB_TOKEN    GitHub token with contents read/write access
    SYNCWATCH_PUBLIC_URL      optional public URL (e.g. wss://your-worker...)

Run with --help to see the full setup guide. For the Cloudflare Worker
deployment see cloudflare/README.md and configure the Worker with the same
repository settings (GITHUB_REPO, GITHUB_PATH, GITHUB_BRANCH, GITHUB_TOKEN).
"""
import argparse
import asyncio
import json
import logging
import os
import socket
import sys
import time
import urllib.error
import urllib.request
from collections import deque
from dataclasses import dataclass, field
from typing import Dict, Optional
from urllib.parse import quote

import ssl

# ── Disable SSL verification for servers that lack CA certs (e.g. Windows RDP) ──
try:
    _create_unverified_https_context = ssl._create_unverified_context
except AttributeError:
    pass
else:
    ssl._create_default_https_context = _create_unverified_https_context

import websockets

# ── Logging ──────────────────────────────────────────────
logging.basicConfig(
    level=logging.WARNING,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("SyncWatchServer")

# ── Load .env file (manually, no dependency needed) ──
def _load_dotenv_file(env_path: str) -> bool:
    """Manually parse a .env file and set os.environ if NOT already set.
    
    ⚠ Never overrides existing environment variables (e.g. from a hosting
    platform like Railway). The .env file only provides fallback defaults.
    """
    if not os.path.isfile(env_path):
        return False
    try:
        with open(env_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, val = line.partition("=")
                key = key.strip()
                val = val.strip()
                # Remove surrounding quotes if present
                if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
                    val = val[1:-1]
                if key and key not in os.environ:  # ← Don't override existing env vars
                    os.environ[key] = val
        return True
    except Exception:
        return False


def _load_env_file():
    """Load .env from multiple locations to support both script and PyInstaller EXE.
    
    First tries to use python-dotenv if available, then falls back to manual parsing.
    """
    # Possible locations for .env (in priority order)
    candidates = []

    # 1. PyInstaller EXE directory (r"C:\...\SyncWatchLz")
    if getattr(sys, 'frozen', False):
        exe_dir = os.path.dirname(sys.executable)
        candidates.append(os.path.join(exe_dir, ".env"))
        # Also check _internal alongside server EXE
        internal_dir = os.path.join(exe_dir, "_internal")
        candidates.append(os.path.join(internal_dir, ".env"))

    # 2. Current working directory
    candidates.append(os.path.join(os.getcwd(), ".env"))

    # 3. Script directory (for development)
    try:
        script_dir = os.path.dirname(os.path.abspath(__file__))
        candidates.append(os.path.join(script_dir, ".env"))
    except Exception:
        pass

    # Try each location — deduplicate while preserving order
    seen = set()
    for env_path in candidates:
        normalized = os.path.normcase(os.path.normpath(env_path))
        if normalized in seen:
            continue
        seen.add(normalized)
        if os.path.isfile(env_path):
            # Try dotenv first, fallback to manual
            try:
                from dotenv import load_dotenv
                if load_dotenv(env_path):
                    log.info("Loaded .env from: %s", env_path)
                    return True
            except ImportError:
                pass
            # Manual parse
            if _load_dotenv_file(env_path):
                log.info("Loaded .env (manual) from: %s", env_path)
                return True

    return False


env_loaded = _load_env_file()
if not env_loaded:
    # Final fallback: try CWD with dotenv
    try:
        from dotenv import load_dotenv
        if load_dotenv():
            log.info("Loaded .env from current directory")
    except ImportError:
        pass
    # Final manual fallback
    if _load_dotenv_file(os.path.join(os.getcwd(), ".env")):
        log.info("Loaded .env (manual) from current directory")


# ── Server registry configuration (your own GitHub repo) ──
DEFAULT_GITHUB_PATH = "syncwatch_servers.json"
DEFAULT_GITHUB_BRANCH = "main"


def _normalize_github_repo(value: str) -> str:
    """Normalize a GitHub repository input to 'owner/repo' (or '')."""
    text = (value or "").strip()
    if not text:
        return ""
    lower = text.lower()
    for prefix in (
        "https://github.com/",
        "http://github.com/",
        "https://www.github.com/",
        "http://www.github.com/",
        "github.com/",
        "www.github.com/",
    ):
        if lower.startswith(prefix):
            text = text[len(prefix):]
            break
    text = text.split("?", 1)[0].split("#", 1)[0].strip("/")
    if text.lower().endswith(".git"):
        text = text[:-4]
    parts = [part for part in text.split("/") if part]
    if len(parts) < 2:
        return ""
    return f"{parts[0]}/{parts[1]}"


def _normalize_github_path(value: str) -> str:
    text = (value or "").strip().replace("\\", "/").strip("/")
    return text or DEFAULT_GITHUB_PATH


def _normalize_github_branch(value: str) -> str:
    return (value or "").strip() or DEFAULT_GITHUB_BRANCH


def _setup_guide_text(port: int = 8765) -> str:
    return f"""\
================================================================
  SyncWatch Server - configure your own server list (GitHub)
================================================================
This server does not use anyone else's repository. To make it appear in
your own SyncWatch server list, configure your own GitHub repository:

  1. Use your own GitHub repository (or your fork) and create a server-list
     JSON file there, e.g. syncwatch_servers.json containing: []

  2. Create a GitHub token that can read/write repository contents.

  3. Put these values in a .env file next to the server or in environment
     variables (CLI flags --repo, --path, --branch, --github-token,
     --public-url also work):
       SYNCWATCH_GITHUB_REPO=your-username/your-repo
       SYNCWATCH_GITHUB_PATH=syncwatch_servers.json
       SYNCWATCH_GITHUB_BRANCH=main
       SYNCWATCH_GITHUB_TOKEN=your_github_token
       SYNCWATCH_PUBLIC_URL=ws://YOUR_PUBLIC_ADDRESS:{port}
         (optional; e.g. wss://your-worker.your-subdomain.workers.dev)

  4. Start the server. It registers itself in your repository's JSON file.

  5. In the SyncWatch client open Settings and enter the SAME repository
     (owner/repo), branch, and JSON file path under SERVER LIST SOURCE.

  6. Optional Cloudflare Workers + Durable Object server: deploy the code
     in cloudflare/ (see cloudflare/README.md) using YOUR Cloudflare
     account and set the Worker's GITHUB_REPO, GITHUB_PATH, GITHUB_BRANCH
     and GITHUB_TOKEN to your own repository and token. Never publish to
     someone else's server list.

The server can still run locally without registration, but it will not
appear in any server list until the values above are configured.
================================================================"""


# ── Protocol v2 (backward-compatible additive fields) ────
PROTOCOL_VERSION = 2
SERVER_CAPABILITIES = ["clock", "sched", "batch"]
_BATCH_WINDOW_S = 0.02
_SEND_TIMEOUT_S = 10.0
_CLIENT_QUEUE_LIMIT = 256
_DRIFT_THRESHOLD_S = 0.75
_DRIFT_COOLDOWN_S = 4.0


def server_now_ms() -> int:
    return int(time.time() * 1000)


def _as_float(value, default: float = 0.0) -> float:
    if isinstance(value, bool) or value is None:
        return default
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if number != number or number in (float("inf"), float("-inf")):
        return default
    return number


def _message_type(raw: str) -> str:
    """Fast extraction of the type from a JSON message we encoded ourselves."""
    prefix = '{"type": "'
    if raw.startswith(prefix):
        end = raw.find('"', len(prefix))
        if end > 0:
            return raw[len(prefix):end]
    try:
        return str(json.loads(raw).get("type", ""))
    except Exception:
        return ""


# ── Protocol constants (mirror core/protocol.py) ─────────
class MsgType:
    JOIN = "join"
    STATE_UPDATE = "state_update"
    CHAT = "chat"
    FILE_INFO = "file_info"
    READY = "ready"
    KICK = "kick"
    SET_PERMISSION = "set_permission"
    MAKE_READY = "make_ready"
    MAKE_NOT_READY = "make_not_ready"
    MUTE_CHAT = "mute_chat"
    MUTE_USER = "mute_user"
    READY_ALL = "ready_all"
    UNREADY_ALL = "unready_all"
    WELCOME = "welcome"
    USER_JOINED = "user_joined"
    USER_LEFT = "user_left"
    SYNC = "sync"
    CHAT_BROADCAST = "chat_broadcast"
    USER_UPDATE = "user_update"
    KICKED = "kicked"
    PERMISSION_UPDATE = "permission_update"
    CHAT_MUTED = "chat_muted"
    ERROR = "error"
    ALL_READY = "all_ready"
    PONG = "pong"
    BATCH = "batch"
    CLEANUP_REQUEST = "cleanup_request"
    CLEANUP_RESPONSE = "cleanup_response"

    # Room count query
    ROOM_COUNT_REQUEST = "room_count_request"
    ROOM_COUNT_RESPONSE = "room_count_response"


def encode(msg_type: str, **kwargs) -> str:
    return json.dumps({"type": msg_type, **kwargs})


def decode(data: str) -> dict:
    return json.loads(data)


# ── Room state (per-session) ────────────────────────────
@dataclass
class UserInfo:
    username: str
    is_host: bool = False
    is_ready: bool = False
    file_name: str = ""
    file_size: int = 0
    file_duration: float = 0.0
    join_time: float = 0.0  # timestamp when user joined
    permissions: Dict[str, bool] = field(default_factory=lambda: {
        "chat": True, "kick": False, "make_ready": False, "mute_user": False,
    })

    def to_dict(self) -> dict:
        return {
            "username": self.username, "is_host": self.is_host,
            "is_ready": self.is_ready, "file_name": self.file_name,
            "file_size": self.file_size, "file_duration": self.file_duration,
            "permissions": dict(self.permissions),
        }


class _ClientSession:
    """Per-client non-blocking writer with coalescing + optional batching.

    Incoming requests are unchanged; v2 clients receive bursts inside a single
    ``batch`` envelope and stale ``sync``/``pong`` messages waiting in a slow
    client's queue are coalesced so one slow socket never stalls the room.
    """

    def __init__(self, room: 'Room', username: str, websocket, caps, rtt_ms: float = 0.0):
        self.room = room
        self.username = username
        self.ws = websocket
        self.caps = {str(c) for c in caps} if isinstance(caps, (list, tuple, set)) else set()
        self.batch_enabled = "batch" in self.caps
        self.rtt_ms = max(0.0, min(5000.0, _as_float(rtt_ms)))
        self.queue = deque()  # [(msg_type, raw), ...]
        self.event = asyncio.Event()
        self.task: Optional[asyncio.Task] = None
        self.close_when_drained = False
        self.closed = False
        self.sent_messages = 0
        self.sent_batches = 0

    def start(self):
        self.task = asyncio.create_task(self._writer())

    def enqueue(self, message: str, msg_type: Optional[str] = None):
        if self.closed:
            return
        mtype = msg_type or _message_type(message)
        # Coalesce pending state/pong updates: only the latest matters.
        # Only replace the tail entry: earlier SYNC/PONG messages may be
        # causally ordered before ALL_READY/USER_UPDATE/CHAT (e.g. a playing
        # SYNC followed by ALL_READY, then a quick pause SYNC).  Replacing an
        # older entry in place would move the newer SYNC before those events.
        if mtype in (MsgType.SYNC, MsgType.PONG):
            if self.queue and self.queue[-1][0] == mtype:
                self.queue[-1] = (mtype, message)
                self.event.set()
                return
        if len(self.queue) >= _CLIENT_QUEUE_LIMIT:
            # Drop the oldest coalescable item first, then mark the slow client
            # for closure once the queue drains to keep memory bounded.
            removed = False
            for idx, (qtype, _raw) in enumerate(self.queue):
                if qtype in (MsgType.SYNC, MsgType.PONG):
                    del self.queue[idx]
                    removed = True
                    break
            if not removed:
                self.close_when_drained = True
                if len(self.queue) >= _CLIENT_QUEUE_LIMIT:
                    self.queue.popleft()
        self.queue.append((mtype, message))
        self.event.set()

    def kick(self, message: str):
        self.close_when_drained = True
        self.enqueue(message, MsgType.KICKED)

    def shutdown(self):
        self.closed = True
        if self.task is not None:
            self.task.cancel()

    async def _send_payload(self, payload: str):
        await asyncio.wait_for(self.ws.send(payload), timeout=_SEND_TIMEOUT_S)
        self.sent_messages += 1

    async def _writer(self):
        try:
            while not self.closed:
                await self.event.wait()
                self.event.clear()
                if not self.queue:
                    continue
                if self.batch_enabled:
                    # Short collection window turns a burst (e.g. sync + chat)
                    # into one outgoing frame without adding server requests.
                    await asyncio.sleep(_BATCH_WINDOW_S)
                while self.queue:
                    if self.batch_enabled:
                        items = list(self.queue)
                        self.queue.clear()
                        if len(items) == 1:
                            payload = items[0][1]
                        else:
                            payload = (
                                '{"type": "batch", "messages": ['
                                + ", ".join(raw for _t, raw in items)
                                + "]}"
                            )
                            self.sent_batches += 1
                        await self._send_payload(payload)
                    else:
                        _type, raw = self.queue.popleft()
                        await self._send_payload(raw)
                if self.close_when_drained:
                    try:
                        await self.ws.close()
                    except Exception:
                        pass
                    break
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            log.info("[%s] Send to '%s' ended: %s",
                     getattr(self.room, "room_name", "?"), self.username, exc)
            self.closed = True
            try:
                await self.ws.close()
            except Exception:
                pass


class Room:
    """A single synchronized room within the multi-room server."""

    def __init__(self, room_name: str, password: str = "",
                 max_users: int = 10, host_username: str = "Host",
                 share_info: bool = True, features_enabled: bool = False,
                 room_token: str = "", server: 'SyncWatchServer' = None):
        self.room_name = room_name
        self.password = password
        self.max_users = max_users
        self.host_username = host_username
        self.share_info = share_info
        self.features_enabled = features_enabled
        self.room_token = room_token

        self.position: float = 0.0
        self.paused: bool = True
        self.last_update_time: float = time.time()
        self.set_by: str = host_username
        self.state_seq: int = 1
        self.play_at_ms: int = 0

        self.users: Dict[str, UserInfo] = {}
        self.connections: Dict[str, websockets.WebSocketServerProtocol] = {}
        self._sessions: Dict[str, _ClientSession] = {}

        self.host_file_name: str = ""
        self.host_file_size: int = 0
        self.chat_muted: bool = False

        self._parent_server = server  # Reference to SyncWatchServer for cleanup
        self._state_lock = asyncio.Lock()
        self._last_drift_correction: Dict[str, float] = {}

    def get_current_position(self) -> float:
        return self.get_current_position_at(time.time())

    def get_current_position_at(self, now_sec: float) -> float:
        if not self.paused:
            return self.position + max(0.0, now_sec - self.last_update_time)
        return self.position

    def _adaptive_lead_ms(self) -> int:
        max_rtt = 0.0
        for session in self._sessions.values():
            if not session.closed:
                max_rtt = max(max_rtt, session.rtt_ms)
        return int(max(120.0, min(650.0, 90.0 + max_rtt * 0.8)))

    def _make_sync_fields(self, set_by: str, now_ms: Optional[int] = None) -> dict:
        """Build SYNC fields anchored at the current server timestamp."""
        ts_ms = server_now_ms() if now_ms is None else now_ms
        now_sec = ts_ms / 1000.0
        return {
            "position": self.get_current_position_at(now_sec),
            "paused": self.paused,
            "set_by": set_by,
            "server_ts": ts_ms,
            "seq": self.state_seq,
            "play_at": self.play_at_ms if (not self.paused and self.play_at_ms) else 0,
        }

    def _next_seq(self) -> int:
        self.state_seq += 1
        return self.state_seq

    def _mark_paused(self, set_by: str = "System"):
        """Freeze the timeline at its current position."""
        if not self.paused:
            self.position = self.get_current_position()
        self.paused = True
        self.last_update_time = time.time()
        self.play_at_ms = 0
        self.set_by = set_by

    def _mark_playing(self, start_position: float, set_by: str):
        """Start/restart playback with an adaptive scheduling lead."""
        now_ms = server_now_ms()
        now_sec = now_ms / 1000.0
        self.position = max(0.0, float(start_position))
        self.paused = False
        self.last_update_time = now_sec
        self.play_at_ms = now_ms + self._adaptive_lead_ms()
        self.set_by = set_by

    async def _broadcast_state(self, set_by: str, exclude: Optional[str] = None,
                                bump_seq: bool = True, echo_v2_actor: bool = False):
        if bump_seq:
            self._next_seq()
        fields = self._make_sync_fields(set_by)
        message = encode(MsgType.SYNC, **fields)
        if exclude is None:
            await self.broadcast(message)
            return
        # Legacy clients keep the old "sender is excluded" behaviour.  v2
        # clients need the authoritative SYNC even for their own action so
        # their clock-synced timeline (seq/play_at) stays accurate.
        for name, session in list(self._sessions.items()):
            if session.closed:
                continue
            if name == exclude and not (echo_v2_actor and "sched" in session.caps):
                continue
            session.enqueue(message, MsgType.SYNC)

    def _enqueue_to(self, username: str, message: str, msg_type: Optional[str] = None):
        session = self._sessions.get(username)
        if session:
            session.enqueue(message, msg_type)

    def _send_pong(self, username: str, client_ts):
        """Reply to an existing heartbeat with a clock sample (outgoing only)."""
        if client_ts is None:
            return
        session = self._sessions.get(username)
        if not session:
            return
        session.enqueue(encode(
            MsgType.PONG,
            client_ts=client_ts,
            server_ts=server_now_ms(),
            rtt_ms=int(round(session.rtt_ms)),
        ), MsgType.PONG)

    def _note_client_stats(self, username: str, msg: dict):
        session = self._sessions.get(username)
        if not session:
            return
        if "rtt_ms" in msg:
            session.rtt_ms = max(0.0, min(5000.0, _as_float(msg.get("rtt_ms"), session.rtt_ms)))

    async def handle_connection(self, websocket, username: str, password: str,
                                is_host: bool, client_info: Optional[dict] = None):
        """Handle a new user joining this room."""
        registered = False
        session: Optional[_ClientSession] = None
        try:
            # Validate
            if not username:
                await websocket.send(encode(MsgType.ERROR, message="Username is required"))
                return

            if self.password and password != self.password:
                await websocket.send(encode(MsgType.ERROR, message="Invalid room password"))
                return

            if len(self.users) >= self.max_users:
                await websocket.send(encode(MsgType.ERROR, message="Room is full"))
                return

            if username in self.users:
                await websocket.send(encode(MsgType.ERROR, message="Username already taken"))
                return

            user = UserInfo(username=username, is_host=is_host, join_time=time.time())
            if not is_host:
                user.permissions["kick"] = self.features_enabled
                user.permissions["make_ready"] = self.features_enabled
                user.permissions["mute_user"] = self.features_enabled
            else:
                user.permissions["kick"] = True
                user.permissions["make_ready"] = True
                user.permissions["mute_user"] = True
            client_info = client_info or {}
            self.users[username] = user
            self.connections[username] = websocket
            session = _ClientSession(
                self, username, websocket,
                caps=client_info.get("caps", []),
                rtt_ms=_as_float(client_info.get("rtt_ms"), 0.0),
            )
            self._sessions[username] = session
            registered = True

            log.info("[%s] User '%s' joined — total: %d",
                     self.room_name, username, len(self.users))

            # Send welcome (direct, before the writer task starts so it is
            # always the first frame on the socket).
            user_list = {n: u.to_dict() for n, u in self.users.items()}
            ts_ms = server_now_ms()
            welcome_kwargs = dict(
                room=self.room_name,
                host=self.host_username,
                users=user_list,
                position=self.get_current_position_at(ts_ms / 1000.0),
                paused=self.paused,
                host_file_name=self.host_file_name,
                host_file_size=self.host_file_size,
                share_info=self.share_info,
                features_enabled=self.features_enabled,
                chat_muted=self.chat_muted,
                proto=PROTOCOL_VERSION,
                caps=SERVER_CAPABILITIES,
                server_ts=ts_ms,
                seq=self.state_seq,
                play_at=self.play_at_ms if (not self.paused and self.play_at_ms) else 0,
            )
            if client_info.get("client_ts") is not None:
                welcome_kwargs["client_ts"] = client_info.get("client_ts")
            await websocket.send(encode(MsgType.WELCOME, **welcome_kwargs))
            session.start()

            # Notify others
            await self.broadcast(
                encode(MsgType.USER_JOINED, username=username, user=user.to_dict()),
                exclude=username,
            )

            log.info("[%s] User '%s' joined successfully", self.room_name, username)

            # If others exist, pause for new user
            if len(self.users) > 1:
                user.is_ready = False
                self._mark_paused("System")
                self._next_seq()

                await self.broadcast(encode(
                    MsgType.USER_UPDATE, username=username, user=user.to_dict(),
                    host_file_name=self.host_file_name, host_file_size=self.host_file_size,
                ))
                await self._broadcast_state("System", bump_seq=False)
                await self.broadcast(encode(
                    MsgType.CHAT_BROADCAST, username="System",
                    message=f"{username} joined — waiting for them to get ready.",
                ))

            # Message loop
            async for raw in websocket:
                try:
                    msg = decode(raw)
                    if not isinstance(msg, dict):
                        continue
                    if msg.get("type") == MsgType.BATCH:
                        # One incoming request carrying several client events.
                        items = msg.get("messages")
                        if isinstance(items, list):
                            for item in items[:64]:
                                if isinstance(item, dict):
                                    await self.handle_message(username, item)
                    else:
                        await self.handle_message(username, msg)
                except json.JSONDecodeError:
                    log.warning("[%s] Invalid JSON from '%s'", self.room_name, username)
                except Exception as e:
                    log.error("[%s] Error handling message from '%s': %s",
                              self.room_name, username, e)
        except websockets.ConnectionClosed:
            log.info("[%s] Connection closed: %s", self.room_name, username)
        finally:
            if session is not None:
                session.shutdown()
                self._sessions.pop(username, None)
            if registered and username in self.users:
                was_host = (username == self.host_username)
                del self.users[username]
                self.connections.pop(username, None)

                self._mark_paused("System")
                self._next_seq()

                # ── Host transfer: if the host left, give host to the longest-connected user ──
                if was_host and self.users:
                    # Find user with earliest join_time (longest connected)
                    new_host = min(self.users.items(), key=lambda item: item[1].join_time)
                    new_username = new_host[0]
                    new_user = new_host[1]
                    # Set new host
                    new_user.is_host = True
                    new_user.permissions["kick"] = True
                    new_user.permissions["make_ready"] = True
                    new_user.permissions["mute_user"] = True
                    self.host_username = new_username
                    self.set_by = new_username
                    log.info("[%s] Host transferred to '%s' (was '%s')",
                             self.room_name, new_username, username)

                    # Notify everyone about new host, include room_token for the new host
                    await self.broadcast(encode(
                        MsgType.USER_UPDATE, username=new_username, user=new_user.to_dict(),
                        room_token=self.room_token,
                    ))
                    await self.broadcast(encode(
                        MsgType.CHAT_BROADCAST, username="System",
                        message=f"Host left — {new_username} is now the new host.",
                    ))

                await self.broadcast(encode(MsgType.USER_LEFT, username=username))
                await self._broadcast_state("System", bump_seq=False)
                await self.broadcast(encode(
                    MsgType.CHAT_BROADCAST, username="System",
                    message=f"{username} left the room",
                ))
                log.info("[%s] User '%s' left", self.room_name, username)

                # Fix 3: Clean up empty rooms (room is deleted from server's _rooms dict
                # by the calling code in global_handler)

    async def handle_message(self, username: str, msg: dict):
        msg_type = msg.get("type")
        user = self.users.get(username)
        if not user:
            return
        self._note_client_stats(username, msg)

        if msg_type == MsgType.STATE_UPDATE:
            await self._handle_state_update(username, user, msg)
        elif msg_type == MsgType.CHAT:
            await self._handle_chat(username, user, msg)
        elif msg_type == MsgType.FILE_INFO:
            await self._handle_file_info(username, user, msg)
        elif msg_type == MsgType.READY:
            await self._handle_ready(username, user, msg)
        elif msg_type == MsgType.KICK:
            await self._handle_kick(username, msg)
        elif msg_type == MsgType.SET_PERMISSION:
            await self._handle_set_permission(username, msg)
        elif msg_type == MsgType.MAKE_READY:
            await self._handle_make_ready(username, msg)
        elif msg_type == MsgType.MAKE_NOT_READY:
            await self._handle_make_not_ready(username, msg)
        elif msg_type == MsgType.MUTE_CHAT:
            await self._handle_mute_chat(username, msg)
        elif msg_type == MsgType.MUTE_USER:
            await self._handle_mute_user(username, msg)
        elif msg_type == MsgType.READY_ALL:
            await self._handle_ready_all(username)
        elif msg_type == MsgType.UNREADY_ALL:
            await self._handle_unready_all(username)
        elif msg_type == MsgType.CLEANUP_REQUEST:
            await self._handle_cleanup_request(username, msg)

    # ── Message handlers (same logic as original SyncServer) ──

    async def _handle_state_update(self, username: str, user: UserInfo, msg: dict):
        async with self._state_lock:
            await self._do_state_update(username, user, msg)

    async def _do_state_update(self, username: str, user: UserInfo, msg: dict):
        is_host = (username == self.host_username)
        is_pause = bool(msg.get("paused", self.paused))
        new_position = _as_float(msg.get("position", self.position), self.position)
        is_heartbeat = bool(msg.get("heartbeat", False))

        if is_heartbeat:
            # Piggyback the clock sample reply onto the existing heartbeat:
            # outgoing pong costs zero additional incoming requests.
            self._send_pong(username, msg.get("client_ts"))
            now_sec = time.time()
            if is_host:
                was_paused = self.paused
                self.position = new_position
                self.paused = is_pause
                self.last_update_time = now_sec
                self.set_by = username
                self._next_seq()
                if is_pause:
                    self.play_at_ms = 0
                elif was_paused:
                    # Host resumed playback: schedule a synchronized start.
                    self.play_at_ms = server_now_ms() + self._adaptive_lead_ms()
                    await self._broadcast_state(
                        username, exclude=username, bump_seq=False, echo_v2_actor=True,
                    )
            else:
                if not is_pause and not self.paused:
                    now_ms = server_now_ms()
                    if self.play_at_ms and now_ms < self.play_at_ms:
                        return
                    expected = self.get_current_position_at(now_ms / 1000.0)
                    drift = abs(new_position - expected)
                    last_corr = self._last_drift_correction.get(username, 0.0)
                    if drift > _DRIFT_THRESHOLD_S and (now_sec - last_corr) > _DRIFT_COOLDOWN_S:
                        self._last_drift_correction[username] = now_sec
                        fields = self._make_sync_fields("System", now_ms)
                        fields["position"] = expected
                        self._enqueue_to(username, encode(MsgType.SYNC, **fields), MsgType.SYNC)
            return

        old_paused = self.paused
        now_ms = server_now_ms()
        old_position = self.get_current_position_at(now_ms / 1000.0)
        paused_changed = (is_pause != old_paused)
        seeked = abs(new_position - old_position) > 2.0

        # Non-host timestamp-only updates must never overwrite the room's
        # authoritative timeline (only the host anchors time).
        if not is_host and not paused_changed and not seeked:
            return

        if is_pause and paused_changed:
            user.is_ready = False
            await self.broadcast(encode(
                MsgType.USER_UPDATE, username=username, user=user.to_dict(),
            ))

        became_all_ready = False
        if not is_pause and paused_changed:
            not_ready_users = [n for n, u in self.users.items() if not u.is_ready]
            if len(not_ready_users) == 0:
                pass
            elif len(not_ready_users) == 1 and not_ready_users[0] == username:
                user.is_ready = True
                await self.broadcast(encode(
                    MsgType.USER_UPDATE, username=username, user=user.to_dict(),
                ))
                became_all_ready = all(u.is_ready for u in self.users.values())
            else:
                self._mark_paused("System")
                self._next_seq()
                await self._broadcast_state("System", bump_seq=False)
                return

        if not is_pause and not all(u.is_ready for u in self.users.values()):
            self._mark_paused("System")
            self._next_seq()
            await self._broadcast_state("System", bump_seq=False)
            return

        now_sec = time.time()
        if not paused_changed and not seeked:
            # Host timestamp refresh only; keep the room timeline anchored.
            if is_host:
                self.position = new_position
                self.paused = is_pause
                self.last_update_time = now_sec
                self.play_at_ms = self.play_at_ms if not is_pause else 0
                self.set_by = username
                self._next_seq()
            return

        if is_pause:
            self.paused = True
            self.position = new_position
            self.last_update_time = now_sec
            self.play_at_ms = 0
            self.set_by = username
        else:
            self._mark_playing(new_position, username)

        self._next_seq()
        await self._broadcast_state(
            username, exclude=username, bump_seq=False, echo_v2_actor=True,
        )
        if became_all_ready:
            # SYNC is queued before ALL_READY so v2 clients arm their expected
            # start time first; legacy clients unpause immediately on ALL_READY.
            await self.broadcast(encode(MsgType.ALL_READY))

        if seeked:
            t = self._fmt_time(new_position)
            await self.broadcast(encode(
                MsgType.CHAT_BROADCAST, username="System",
                message=f"{username} seeked to {t}",
            ))
        if paused_changed:
            action = "paused" if is_pause else "resumed playback"
            await self.broadcast(encode(
                MsgType.CHAT_BROADCAST, username="System",
                message=f"{username} {action}",
            ))

    async def _handle_chat(self, username: str, user: UserInfo, msg: dict):
        is_host = (username == self.host_username)
        if not is_host and not user.permissions.get("chat", True):
            return
        if not is_host and self.chat_muted:
            return
        message = str(msg.get("message", ""))[:500]
        if message.strip():
            await self.broadcast(encode(
                MsgType.CHAT_BROADCAST, username=username, message=message,
            ))

    async def _handle_file_info(self, username: str, user: UserInfo, msg: dict):
        old_file = user.file_name
        user.file_name = str(msg.get("file_name", ""))
        user.file_size = int(msg.get("file_size", 0))
        user.file_duration = float(msg.get("file_duration", 0.0))
        user.is_ready = False

        if username == self.host_username:
            self.host_file_name = user.file_name
            self.host_file_size = user.file_size

        await self.broadcast(encode(
            MsgType.USER_UPDATE, username=username, user=user.to_dict(),
            host_file_name=self.host_file_name, host_file_size=self.host_file_size,
        ))

        self._mark_paused("System")
        self._next_seq()
        await self._broadcast_state("System", bump_seq=False)

        if not user.file_name:
            await self.broadcast(encode(
                MsgType.CHAT_BROADCAST, username="System",
                message=f"{username} closed VLC.",
            ))
        elif old_file:
            await self.broadcast(encode(
                MsgType.CHAT_BROADCAST, username="System",
                message=f"{username} changed their file to: {user.file_name}",
            ))
        else:
            await self.broadcast(encode(
                MsgType.CHAT_BROADCAST, username="System",
                message=f"{username} loaded: {user.file_name}",
            ))

    async def _auto_play_if_all_ready(self):
        """Start a scheduled synchronized playback when everyone is ready."""
        if not self.users or not all(u.is_ready for u in self.users.values()):
            return
        if self.paused:
            self._mark_playing(self.position, "System")
            self._next_seq()
            # SYNC first so v2 clients arm their scheduled start before
            # ALL_READY arrives; legacy clients simply follow the SYNC.
            await self._broadcast_state("System", bump_seq=False)
        await self.broadcast(encode(MsgType.ALL_READY))

    async def _handle_ready(self, username: str, user: UserInfo, msg: dict):
        was_ready = user.is_ready
        user.is_ready = bool(msg.get("is_ready", False))
        await self.broadcast(encode(
            MsgType.USER_UPDATE, username=username, user=user.to_dict(),
        ))
        if was_ready and not user.is_ready:
            self._mark_paused("System")
            self._next_seq()
            await self._broadcast_state("System", bump_seq=False)
            await self.broadcast(encode(
                MsgType.CHAT_BROADCAST, username="System",
                message=f"{username} is no longer ready — paused.",
            ))
        await self._auto_play_if_all_ready()

    async def _handle_ready_all(self, username: str):
        if username != self.host_username or not self.users:
            return
        reference_file = None
        reference_size = None
        for u in self.users.values():
            if not u.file_name:
                return
            if reference_file is None:
                reference_file = u.file_name
                reference_size = u.file_size
            elif u.file_name != reference_file or u.file_size != reference_size:
                return
        for uname, u in self.users.items():
            u.is_ready = True
            await self.broadcast(encode(
                MsgType.USER_UPDATE, username=uname, user=u.to_dict(),
            ))
        await self.broadcast(encode(
            MsgType.CHAT_BROADCAST, username="System",
            message="Host marked all users as ready.",
        ))
        await self._auto_play_if_all_ready()

    async def _handle_unready_all(self, username: str):
        if username != self.host_username:
            return
        for uname, u in self.users.items():
            if uname != self.host_username:
                u.is_ready = False
                await self.broadcast(encode(
                    MsgType.USER_UPDATE, username=uname, user=u.to_dict(),
                ))
        self._mark_paused("System")
        self._next_seq()
        await self._broadcast_state("System", bump_seq=False)
        await self.broadcast(encode(
            MsgType.CHAT_BROADCAST, username="System",
            message="Host marked all users as not ready.",
        ))

    async def _handle_kick(self, username: str, msg: dict):
        is_host = (username == self.host_username)
        user = self.users.get(username)
        if not is_host and (not user or not user.permissions.get("kick", False)):
            return
        target = msg.get("target", "")
        if target in self.connections and target != self.host_username:
            reason = msg.get("reason", f"Kicked by {username}")
            message = encode(MsgType.KICKED, reason=reason)
            session = self._sessions.get(target)
            if session:
                session.kick(message)
            else:
                try:
                    await self.connections[target].send(message)
                    await self.connections[target].close()
                except Exception:
                    pass

    async def _handle_set_permission(self, username: str, msg: dict):
        if username != self.host_username:
            return
        target = msg.get("target", "")
        permission = msg.get("permission", "")
        value = bool(msg.get("value", True))
        if target in self.users and permission in ("chat", "kick", "make_ready", "mute_user"):
            self.users[target].permissions[permission] = value
            await self.broadcast(encode(
                MsgType.PERMISSION_UPDATE, username=target, permission=permission,
                value=value, permissions=self.users[target].permissions,
            ))

    async def _handle_make_ready(self, username: str, msg: dict):
        is_host = (username == self.host_username)
        user = self.users.get(username)
        if not is_host and (not user or not user.permissions.get("make_ready", False)):
            return
        target = msg.get("target", "")
        target_user = self.users.get(target)
        if not target_user or target == self.host_username:
            return
        if not target_user.file_name:
            return
        target_user.is_ready = True
        await self.broadcast(encode(
            MsgType.USER_UPDATE, username=target, user=target_user.to_dict(),
        ))
        await self.broadcast(encode(
            MsgType.CHAT_BROADCAST, username="System",
            message=f"{username} marked {target} as ready.",
        ))
        await self._auto_play_if_all_ready()

    async def _handle_make_not_ready(self, username: str, msg: dict):
        is_host = (username == self.host_username)
        user = self.users.get(username)
        if not is_host and (not user or not user.permissions.get("make_ready", False)):
            return
        target = msg.get("target", "")
        target_user = self.users.get(target)
        if not target_user or target == self.host_username:
            return
        target_user.is_ready = False
        await self.broadcast(encode(
            MsgType.USER_UPDATE, username=target, user=target_user.to_dict(),
        ))
        await self.broadcast(encode(
            MsgType.CHAT_BROADCAST, username="System",
            message=f"{username} marked {target} as not ready.",
        ))
        self._mark_paused("System")
        self._next_seq()
        await self._broadcast_state("System", bump_seq=False)

    async def _handle_mute_chat(self, username: str, msg: dict):
        if username != self.host_username:
            return
        self.chat_muted = bool(msg.get("muted", True))
        await self.broadcast(encode(MsgType.CHAT_MUTED, muted=self.chat_muted))
        state = "muted" if self.chat_muted else "unmuted"
        await self.broadcast(encode(
            MsgType.CHAT_BROADCAST, username="System",
            message=f"Host {state} the chat.",
        ))

    async def _handle_mute_user(self, username: str, msg: dict):
        is_host = (username == self.host_username)
        user = self.users.get(username)
        if not is_host and (not user or not user.permissions.get("mute_user", False)):
            return
        target = msg.get("target", "")
        target_user = self.users.get(target)
        if not target_user or target == self.host_username:
            return
        muted = bool(msg.get("muted", True))
        target_user.permissions["chat"] = not muted
        await self.broadcast(encode(
            MsgType.PERMISSION_UPDATE, username=target, permission="chat",
            value=not muted, permissions=target_user.permissions,
        ))
        state = "muted" if muted else "unmuted"
        await self.broadcast(encode(
            MsgType.CHAT_BROADCAST, username="System",
            message=f"{username} {state} {target}.",
        ))

    async def broadcast(self, message: str, exclude: str = None):
        """Queue a broadcast without blocking on slow client sockets."""
        if not self._sessions:
            return
        msg_type = _message_type(message)
        for name, session in list(self._sessions.items()):
            if name == exclude or session.closed:
                continue
            session.enqueue(message, msg_type)

    async def _handle_cleanup_request(self, username: str, msg: dict):
        """Handle a CLEANUP_REQUEST from a connected client.
        
        Only the host can trigger this. The Room delegates to the parent
        SyncWatchServer which verifies dead servers via TCP ping and removes
        them from GitHub.
        """
        if username != self.host_username:
            return

        if not self._parent_server:
            if username in self._sessions:
                self._enqueue_to(username, encode(
                    MsgType.CLEANUP_RESPONSE,
                    removed=0, online=0, error="Server has no GitHub token",
                ), MsgType.CLEANUP_RESPONSE)
            return

        log.info("[%s] Host '%s' requested server cleanup", self.room_name, username)

        # Run cleanup in executor to avoid blocking the event loop
        def _do_cleanup():
            try:
                result = self._parent_server.cleanup_dead_servers()
                return result
            except Exception as e:
                return {"removed": 0, "online": 0, "error": str(e)}

        loop = asyncio.get_event_loop()
        result = await loop.run_in_executor(None, _do_cleanup)

        if username in self._sessions:
            self._enqueue_to(
                username,
                encode(MsgType.CLEANUP_RESPONSE, **result),
                MsgType.CLEANUP_RESPONSE,
            )

    @staticmethod
    def _fmt_time(seconds: float) -> str:
        s = int(seconds)
        h, r = divmod(s, 3600)
        m, sec = divmod(r, 60)
        return f"{h}:{m:02}:{sec:02}" if h else f"{m}:{sec:02}"


# ── Multi-room server ────────────────────────────────────
class SyncWatchServer:
    """Multi-room WebSocket server that manages many rooms."""

    def __init__(self, host: str = "0.0.0.0", port: int = 8765,
                 github_token: str = "", github_repo: str = "",
                 github_path: str = DEFAULT_GITHUB_PATH,
                 github_branch: str = DEFAULT_GITHUB_BRANCH,
                 public_url: str = ""):
        self.host = host
        self.port = port
        self.github_token = (github_token or "").strip()
        self.github_repo = _normalize_github_repo(github_repo)
        self.github_path = _normalize_github_path(github_path)
        self.github_branch = _normalize_github_branch(github_branch)
        self._rooms: Dict[str, Room] = {}
        self._server = None
        self._public_url: str = (public_url or "").strip()
        self._country: str = "Unknown"

    @property
    def registry_configured(self) -> bool:
        """True when both a GitHub repo and token are configured."""
        return bool(self.github_repo and self.github_token)

    @property
    def github_api_url(self) -> str:
        """Contents API URL for the configured server-list file."""
        if not self.github_repo:
            return ""
        path = quote(self.github_path, safe="/")
        return f"https://api.github.com/repos/{self.github_repo}/contents/{path}"

    @property
    def github_get_url(self) -> str:
        """Contents API URL for reading from the configured branch."""
        if not self.github_api_url:
            return ""
        ref = quote(self.github_branch, safe="")
        return f"{self.github_api_url}?ref={ref}"

    def github_headers(self) -> dict:
        return {
            "Authorization": f"token {self.github_token}",
            "User-Agent": "SyncWatchServer/1.0",
            "Accept": "application/vnd.github.v3+json",
        }

    def get_public_ip(self) -> str:
        """Get the server's public IP address."""
        try:
            req = urllib.request.Request(
                "https://api.ipify.org?format=json",
                headers={"User-Agent": "SyncWatchServer/1.0"},
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode())
                return data.get("ip", "0.0.0.0")
        except Exception as e:
            log.warning("Failed to get public IP: %s", e)
        return "0.0.0.0"

    def encrypt_servers_data(self, raw_json: str) -> str:
        """Encrypt server list JSON using AES-256-GCM.
        
        Inlined here so server.py works standalone without core/token_utils.py.
        """
        try:
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM
            import hashlib, base64, os
            key = hashlib.sha256(b"SyncWatch-Server-Data-2026").digest()
            nonce = os.urandom(12)
            ciphertext = AESGCM(key).encrypt(nonce, raw_json.encode("utf-8"), None)
            raw = nonce + ciphertext
            return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
        except Exception as e:
            log.warning("Encryption failed (%s), using plaintext", e)
            return raw_json

    def decrypt_servers_data(self, encrypted: str) -> str:
        """Decrypt server list JSON using AES-256-GCM.
        
        Inlined here so server.py works standalone without core/token_utils.py.
        """
        try:
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM
            import hashlib, base64
            key = hashlib.sha256(b"SyncWatch-Server-Data-2026").digest()
            pad = 4 - len(encrypted) % 4
            if pad != 4:
                encrypted += "=" * pad
            raw = base64.urlsafe_b64decode(encrypted)
            nonce = raw[:12]
            ciphertext = raw[12:]
            plaintext = AESGCM(key).decrypt(nonce, ciphertext, None)
            return plaintext.decode("utf-8")
        except Exception:
            # Fallback: try as plain JSON (legacy / unencrypted)
            return encrypted

    def get_country(self) -> str:
        """Get the server's country from IP geolocation."""
        # Try ip-api.com over HTTP (free tier)
        try:
            req = urllib.request.Request(
                "http://ip-api.com/json/?fields=country",
                headers={"User-Agent": "SyncWatchServer/1.0"},
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode())
                country = data.get("country", "")
                if country:
                    return country
        except Exception:
            pass

        log.warning("Failed to get country from geolocation API")
        return "Unknown"

    def register_on_github(self, retries: int = 3):
        """Register this server in the syncwatch_servers.json on GitHub.
        
        Read-modify-write pattern with SHA conflict retry:
        - Fetches all existing servers from GitHub
        - Adds/updates THIS server's entry (by URL)
        - Writes back the complete list
        - Retries on SHA conflict (409) up to `retries` times
        
        This ensures multiple servers can register concurrently without
        overwriting each other's data.
        """
        if not self.registry_configured:
            if not self.github_repo:
                log.warning("No GitHub repository configured "
                            "(set SYNCWATCH_GITHUB_REPO=owner/repo) - skipping registration")
            else:
                log.warning("No GitHub token provided "
                            "(set SYNCWATCH_GITHUB_TOKEN) - skipping registration")
            return

        # Use the configured public URL if set, otherwise fall back to public IP
        if not self._public_url:
            self._public_url = f"ws://{self.get_public_ip()}:{self.port}"
        self._country = self.get_country()

        # Resolve public IP once (cache it to avoid repeated HTTP calls)
        public_ip = self.get_public_ip()
        is_v6 = ":" in public_ip

        server_entry = {
            "url": self._public_url,
            "country": self._country,
            "port": self.port,
            "host": public_ip,
            "ipv4": "" if is_v6 else public_ip,
            "ipv6": public_ip if is_v6 else "",
            "status": "online",
            "last_seen": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }

        log.info("Registering server: %s [%s]", self._public_url, self._country)

        repo_url = self.github_get_url
        write_url = self.github_api_url
        headers = self.github_headers()

        for attempt in range(retries):
            servers = []
            sha = ""

            try:
                # Get current file content + SHA
                req = urllib.request.Request(repo_url, headers=headers)
                with urllib.request.urlopen(req, timeout=15) as resp:
                    data = json.loads(resp.read().decode())
                    sha = data.get("sha", "")
                    content_b64 = data.get("content", "")
                    import base64
                    try:
                        if content_b64:
                            raw_decoded = base64.b64decode(content_b64).decode("utf-8")
                            if raw_decoded.strip():
                                # Data on GitHub is encrypted — decrypt first
                                try:
                                    decrypted = self.decrypt_servers_data(raw_decoded)
                                    servers = json.loads(decrypted)
                                except Exception:
                                    # Fallback: try as plain JSON (legacy entries)
                                    servers = json.loads(raw_decoded)
                    except (json.JSONDecodeError, Exception) as e:
                        log.warning("Could not parse existing servers JSON (%s), starting fresh", e)
                        servers = []
            except urllib.error.HTTPError as e:
                body = e.read().decode(errors="replace")
                if e.code == 404:
                    # File doesn't exist yet — will be created
                    log.info("syncwatch_servers.json does not exist yet — will create it")
                elif e.code == 401:
                    log.error("GitHub authentication failed (HTTP 401). "
                              "Your GITHUB_TOKEN may be expired or lacks 'repo' scope. "
                              "Server will run without registration.")
                    return  # Unrecoverable — don't retry, don't fall through to warning
                else:
                    log.warning("Failed to fetch servers file (HTTP %d): %s", e.code, body)
                    continue  # Retry
            except Exception as e:
                log.warning("Failed to fetch servers file: %s", e)
                continue  # Retry

            # Remove old entry if this server already exists (by URL), then add new one
            servers = [s for s in servers if s.get("url") != self._public_url]
            servers.append(server_entry)
            servers = servers[-50:]

            # Encrypt and encode
            new_content_json = json.dumps(servers, indent=2, ensure_ascii=False)
            encrypted = self.encrypt_servers_data(new_content_json)
            import base64
            new_content_b64 = base64.b64encode(encrypted.encode("utf-8")).decode()

            payload_dict = {
                "message": f"Register server: {self._public_url}",
                "content": new_content_b64,
                "branch": self.github_branch,
            }
            if sha:
                payload_dict["sha"] = sha

            payload = json.dumps(payload_dict).encode()

            req = urllib.request.Request(
                write_url,
                data=payload,
                headers={**headers, "Content-Type": "application/json"},
                method="PUT",
            )
            try:
                with urllib.request.urlopen(req, timeout=15) as resp:
                    result = json.loads(resp.read().decode())
                    log.info("Server registered on GitHub successfully: %s",
                             result.get("content", {}).get("sha", "")[:8])
                    return  # Success — exit
            except urllib.error.HTTPError as e:
                body = e.read().decode()
                if e.code == 409:
                    # SHA conflict — another server wrote between our read and write
                    log.info("SHA conflict (attempt %d/%d) — retrying read-modify-write...",
                             attempt + 1, retries)
                    continue  # Retry the whole cycle
                log.error("Failed to register server (HTTP %d): %s", e.code, body)
                return  # Non-retryable error
            except Exception as e:
                log.error("Failed to register server: %s", e)
                return

        log.warning("Failed to register server after %d attempts", retries)

    def remove_from_github(self):
        """Remove this server from the GitHub JSON on shutdown."""
        if not self.registry_configured or not self._public_url:
            return

        log.info("Removing server from GitHub registry: %s", self._public_url)
        repo_url = self.github_get_url
        write_url = self.github_api_url
        headers = self.github_headers()

        try:
            req = urllib.request.Request(repo_url, headers=headers)
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode())
                sha = data.get("sha", "")
                import base64
                content_b64 = data.get("content", "")
                raw_decoded = base64.b64decode(content_b64).decode("utf-8")
                # Data on GitHub is encrypted — decrypt first
                try:
                    decrypted = self.decrypt_servers_data(raw_decoded)
                    servers = json.loads(decrypted)
                except Exception:
                    # Fallback: try as plain JSON (legacy entries)
                    servers = json.loads(raw_decoded)
        except Exception as e:
            log.warning("Could not fetch servers file for removal: %s", e)
            return

        servers = [s for s in servers if s.get("url") != self._public_url]
        new_content_json = json.dumps(servers, indent=2, ensure_ascii=False)
        encrypted = self.encrypt_servers_data(new_content_json)
        import base64
        new_content_b64 = base64.b64encode(encrypted.encode()).decode()

        payload = json.dumps({
            "message": f"Remove server: {self._public_url}",
            "content": new_content_b64,
            "sha": sha,
            "branch": self.github_branch,
        }).encode()

        req = urllib.request.Request(
            write_url, data=payload,
            headers={**headers, "Content-Type": "application/json"},
            method="PUT",
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                log.info("Server removed from GitHub successfully")
        except Exception as e:
            log.error("Failed to remove server from GitHub: %s", e)

    def cleanup_dead_servers(self) -> dict:
        """Fetch all servers from GitHub, verify with TCP ping, remove offline ones.
        
        Called by a Room when its host requests cleanup. This runs in an executor
        to avoid blocking the event loop. Returns {"removed": N, "online": M, "error": ""}
        """
        if not self.github_token:
            return {"removed": 0, "online": 0, "error": "No GitHub token configured"}
        if not self.registry_configured:
            return {
                "removed": 0,
                "online": 0,
                "error": "Server registry is not configured (set SYNCWATCH_GITHUB_REPO and SYNCWATCH_GITHUB_TOKEN)",
            }

        log.info("Cleanup: fetching servers list from GitHub\u2026")
        repo_url = self.github_get_url
        write_url = self.github_api_url
        headers = self.github_headers()

        try:
            req = urllib.request.Request(repo_url, headers=headers)
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode())
                sha = data.get("sha", "")
                import base64
                content_b64 = data.get("content", "")
                raw = base64.b64decode(content_b64).decode("utf-8").strip()
                # Try decrypt first (inlined — no dependency on core/token_utils.py)
                try:
                    decrypted = self.decrypt_servers_data(raw)
                    servers = json.loads(decrypted)
                except Exception:
                    servers = json.loads(raw)
        except Exception as e:
            log.error("Cleanup: failed to fetch servers: %s", e)
            return {"removed": 0, "online": 0, "error": str(e)}

        if not isinstance(servers, list) or not servers:
            return {"removed": 0, "online": 0, "error": "No servers found"}

        # Check each server with TCP ping (same logic as ServersManager._check_servers)
        import socket as _sock
        import threading as _threading

        results = [None] * len(servers)
        def _check(idx: int, srv: dict):
            url = srv.get("url", "")
            # Extract hostname from URL
            rest = url
            for prefix in ("wss://", "ws://", "https://", "http://"):
                if rest.startswith(prefix):
                    rest = rest[len(prefix):]
                    break
            if ":" in rest and rest.split(":")[1].split("/")[0].isdigit():
                host = rest.split(":")[0]
                port = int(rest.split(":")[1].split("/")[0])
            else:
                host = rest.split("/")[0]
                port = 443 if url.startswith("wss://") or url.startswith("https://") else 80

            try:
                sock = _sock.socket(_sock.AF_INET, _sock.SOCK_STREAM)
                sock.settimeout(3.0)
                result = sock.connect_ex((host, port))
                sock.close()
                srv["status"] = "online" if result == 0 else "offline"
            except Exception:
                srv["status"] = "offline"
            results[idx] = srv

        threads = []
        for i, srv in enumerate(servers):
            t = _threading.Thread(target=_check, args=(i, srv), daemon=True)
            threads.append(t)
            t.start()
        for t in threads:
            t.join(timeout=4.0)

        checked = [r for r in results if r is not None]
        online = [s for s in checked if s.get("status") == "online"]
        offline = [s for s in checked if s.get("status") != "online"]

        if not offline:
            log.info("Cleanup: all %d servers are online", len(online))
            return {"removed": 0, "online": len(online), "error": ""}

        log.info("Cleanup: %d online, %d offline — removing offline servers", len(online), len(offline))

        # Write back only online servers
        try:
            new_content = json.dumps(online, indent=2, ensure_ascii=False)
            encrypted = self.encrypt_servers_data(new_content)
            new_b64 = base64.b64encode(encrypted.encode("utf-8")).decode()
            payload = json.dumps({
                "message": f"Cleanup: removed {len(offline)} dead servers, {len(online)} remain",
                "content": new_b64,
                "sha": sha,
                "branch": self.github_branch,
            }).encode()
            req = urllib.request.Request(
                write_url, data=payload,
                headers={**headers, "Content-Type": "application/json"},
                method="PUT",
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                result = json.loads(resp.read().decode())
                log.info("Cleanup: GitHub update successful, SHA=%s",
                         result.get("content", {}).get("sha", "")[:8])
                return {"removed": len(offline), "online": len(online), "error": ""}
        except Exception as e:
            log.error("Cleanup: failed to update GitHub: %s", e)
            return {"removed": 0, "online": len(online), "error": str(e)}

    async def global_handler(self, websocket):
        """Handle a new WebSocket connection - parse room from JOIN."""
        room_name = None
        try:
            raw = await asyncio.wait_for(websocket.recv(), timeout=15)
            msg = decode(raw)

            # ROOM_COUNT_REQUEST — simple query, no room needed
            if msg.get("type") == MsgType.ROOM_COUNT_REQUEST:
                await websocket.send(encode(
                    MsgType.ROOM_COUNT_RESPONSE,
                    room_count=len(self._rooms),
                    rooms=[{
                        "name": r.room_name,
                        "users": len(r.users),
                        "max_users": r.max_users,
                    } for r in self._rooms.values()],
                    server_ts=server_now_ms(),
                    client_ts=msg.get("client_ts"),
                    proto=PROTOCOL_VERSION,
                    caps=SERVER_CAPABILITIES,
                ))
                await websocket.close()
                return

            if msg.get("type") != MsgType.JOIN:
                await websocket.send(encode(MsgType.ERROR, message="Expected join message"))
                return

            username = str(msg.get("username", "")).strip()
            password = str(msg.get("password", ""))
            room_name = str(msg.get("room", "")).strip()

            if not room_name:
                await websocket.send(encode(MsgType.ERROR, message="Room name is required"))
                return

            # Check if this is the host creating the room or a joiner
            # Host flag comes from the token/room creation flow
            is_host = bool(msg.get("is_host", False))

            # Validate room access
            if room_name in self._rooms:
                room = self._rooms[room_name]
                # Room exists — if this user claims to be host, reject (room already has a host)
                if is_host:
                    await websocket.send(encode(
                        MsgType.ERROR,
                        message=f"Room '{room_name}' already exists. Use Join with the room token instead."
                    ))
                    return
            else:
                # Room doesn't exist — only host can create it
                if not is_host:
                    await websocket.send(encode(
                        MsgType.ERROR,
                        message=f"Room '{room_name}' not found. Make sure the host has created it."
                    ))
                    return
                # First user creates the room as host
                room_token = str(msg.get("room_token", ""))
                room = Room(
                    room_name=room_name,
                    password=password,
                    max_users=int(msg.get("max_users", 10)),
                    host_username=username,
                    share_info=bool(msg.get("share_info", True)),
                    features_enabled=bool(msg.get("features_enabled", False)),
                    room_token=room_token,
                    server=self,
                )
                self._rooms[room_name] = room
                is_host = True
                log.info("[%s] Room created by '%s'", room_name, username)

            client_info = {
                "caps": msg.get("caps", []),
                "rtt_ms": msg.get("rtt_ms", 0),
                "client_ts": msg.get("client_ts"),
                "proto": msg.get("proto", 1),
            }
            await room.handle_connection(websocket, username, password, is_host, client_info)

            # After connection ends, clean up empty rooms
            if room_name in self._rooms and not self._rooms[room_name].users:
                del self._rooms[room_name]
                log.info("[%s] Room deleted (empty)", room_name)

        except asyncio.TimeoutError:
            log.warning("Connection timed out waiting for join")
        except websockets.ConnectionClosed:
            pass
        except Exception as e:
            log.error("Global handler error: %s", e)

    async def start(self):
        """Start the multi-room WebSocket server."""
        # Register on GitHub with the server's public address (user's own repo)
        if self.registry_configured:
            self.register_on_github()
        else:
            print(_setup_guide_text(self.port))

        self._server = await websockets.serve(
            self.global_handler,
            self.host,
            self.port,
            ping_interval=20,
            ping_timeout=60,
        )

        addr = f"{self.host}:{self.port}"
        log.info("══════════════════════════════════════════════")
        log.info("  SyncWatch Server Started")
        log.info("  Listening on: %s", addr)
        if self._public_url:
            log.info("  Public URL:   %s", self._public_url)
        if self._country:
            log.info("  Country:      %s", self._country)
        log.info("══════════════════════════════════════════════")

        await self._server.wait_closed()

    async def stop(self):
        """Stop the server gracefully."""
        # Remove from GitHub
        self.remove_from_github()

        if self._server:
            self._server.close()
            await self._server.wait_closed()
            log.info("SyncWatch Server stopped")


# ── Main entry point ─────────────────────────────────────
def main():
    parser = argparse.ArgumentParser(
        description="SyncWatch Multi-Room Server",
        epilog=_setup_guide_text(),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--port", "-p", type=int,
                        default=int(os.environ.get("SYNCWATCH_PORT", 8765)),
                        dest="port_flag",
                        help="Server port (default: 8765, from SYNCWATCH_PORT env)")
    parser.add_argument("--host", type=str, default="0.0.0.0",
                        help="Bind address (default: 0.0.0.0)")
    parser.add_argument("--github-token", "-t", type=str,
                        default=os.environ.get("SYNCWATCH_GITHUB_TOKEN", ""),
                        dest="github_token_flag",
                        help="GitHub token for registering in YOUR server list")
    parser.add_argument("--repo", "--github-repo", dest="github_repo",
                        default=os.environ.get("SYNCWATCH_GITHUB_REPO", ""),
                        help="Your GitHub repository as owner/repo "
                             "(default: SYNCWATCH_GITHUB_REPO env)")
    parser.add_argument("--path", "--github-path", dest="github_path",
                        default=os.environ.get("SYNCWATCH_GITHUB_PATH", DEFAULT_GITHUB_PATH),
                        help="Path to the server-list JSON file in your repo "
                             f"(default: {DEFAULT_GITHUB_PATH})")
    parser.add_argument("--branch", "--github-branch", dest="github_branch",
                        default=os.environ.get("SYNCWATCH_GITHUB_BRANCH", DEFAULT_GITHUB_BRANCH),
                        help="Git branch containing the server-list file "
                             f"(default: {DEFAULT_GITHUB_BRANCH})")
    parser.add_argument("--public-url", dest="public_url",
                        default=os.environ.get("SYNCWATCH_PUBLIC_URL", ""),
                        help="Public URL announced to clients "
                             "(default: SYNCWATCH_PUBLIC_URL env or ws://<public-ip>:<port>)")
    # Parse known args first to avoid positional/flag conflicts
    args, remaining = parser.parse_known_args()

    # Use flags by default
    final_port = args.port_flag
    final_github_token = args.github_token_flag

    # Parse remaining as positional (port first, then github token)
    # This allows: python server.py 8765 TOKEN
    # Without the port vs token ambiguity
    if remaining:
        for i, val in enumerate(remaining):
            if i == 0:
                # First positional = port
                try:
                    final_port = int(val)
                except ValueError:
                    # If it's not a number, it might be a github token
                    final_github_token = val
            elif i == 1:
                # Second positional = github token
                final_github_token = val

    server = SyncWatchServer(
        host=args.host,
        port=final_port,
        github_token=final_github_token,
        github_repo=args.github_repo,
        github_path=args.github_path,
        github_branch=args.github_branch,
        public_url=args.public_url,
    )

    try:
        asyncio.run(server.start())
    except KeyboardInterrupt:
        log.info("Shutting down...")
        asyncio.run(server.stop())


if __name__ == "__main__":
    main()