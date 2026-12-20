"""
SyncWatch - WebSocket client with Qt signal integration.

Protocol v2 piggybacks clock samples, RTT reports, and batching onto the
existing JOIN / heartbeat messages so servers receive no extra requests.
Older servers (and the legacy France Worker) simply ignore the extra join
fields and keep working in compatibility mode.
"""
import asyncio
import json
import logging
import time
from collections import deque
from threading import Thread
from typing import Optional

import websockets
from PySide6.QtCore import QObject, Signal

from .protocol import MsgType, encode, decode

log = logging.getLogger(__name__)

_CLIENT_CAPS = list(MsgType.CLIENT_CAPABILITIES)
_OUTBATCH_WINDOW_S = 0.015
_CLOCK_SAMPLES = 8


def _now_ms() -> float:
    return time.time() * 1000.0


def _as_number(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return number


class SyncClient(QObject):
    """WebSocket client that emits Qt signals for GUI updates."""

    # Signals
    connected = Signal()
    disconnected = Signal()
    error_received = Signal(str)
    welcome_received = Signal(dict)
    user_joined = Signal(dict)
    user_left = Signal(str)
    sync_received = Signal(dict)
    chat_received = Signal(str, str)     # username, message
    user_updated = Signal(dict)
    kicked = Signal(str)                 # reason
    permission_updated = Signal(dict)
    chat_muted_changed = Signal(bool)    # muted state
    all_ready = Signal()
    host_transferred = Signal(str)       # new_host username
    cleanup_response = Signal(dict)      # response from CLEANUP_RESPONSE
    latency_updated = Signal(int, float)  # rtt_ms, clock_offset_ms

    def __init__(self, parent=None):
        super().__init__(parent)
        self._ws: Optional[websockets.WebSocketClientProtocol] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[Thread] = None
        self._running = False
        self._had_error = False

        # Protocol / clock state (updated on the asyncio thread)
        self._server_caps: set = set()
        self._proto_version = 1
        self._clock_samples: deque = deque(maxlen=_CLOCK_SAMPLES)
        self._clock_offset_ms = 0.0
        self._rtt_ms = 0.0
        # Latest raw clock sample (display/telemetry only; the smoothed
        # lowest-RTT sample above remains the value used for sync scheduling).
        self._last_rtt_ms = 0.0
        self._last_clock_offset_ms = 0.0

        # Outgoing batching (v2 servers only)
        self._outbox: list = []
        self._flush_handle: Optional[asyncio.Task] = None

        # Local-only telemetry counters (never sent to the server)
        self._stats = {
            "messages_in": 0,
            "messages_out": 0,
            "batches_in": 0,
            "batches_out": 0,
        }

    def connect_to_server(self, url: str, username: str, room: str, password: str = "",
                          is_host: bool = False, max_users: int = 10,
                          share_info: bool = True, features_enabled: bool = False,
                          room_token: str = ""):
        """Connect to a SyncWatch server in a background thread."""
        self._running = True
        self._thread = Thread(
            target=self._run_loop,
            args=(url, username, room, password, is_host, max_users, share_info, features_enabled, room_token),
            daemon=True,
        )
        self._thread.start()

    def _run_loop(self, url: str, username: str, room: str, password: str,
                  is_host: bool = False, max_users: int = 10,
                  share_info: bool = True, features_enabled: bool = False,
                  room_token: str = ""):
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(
                self._connect(url, username, room, password, is_host, max_users, share_info, features_enabled, room_token)
            )
        except Exception as e:
            log.error(f"Client loop error: {e}")
            if not self._had_error:
                self.error_received.emit(str(e))
        finally:
            try:
                self._loop.close()
            except Exception:
                pass
            self._loop = None
            if not self._had_error:
                self.disconnected.emit()

    async def _connect(self, url: str, username: str, room: str, password: str,
                       is_host: bool = False, max_users: int = 10,
                       share_info: bool = True, features_enabled: bool = False,
                       room_token: str = ""):
        self._server_caps = set()
        self._proto_version = 1
        self._clock_samples.clear()
        self._clock_offset_ms = 0.0
        self._rtt_ms = 0.0
        self._last_rtt_ms = 0.0
        self._last_clock_offset_ms = 0.0
        self._outbox = []
        self._flush_handle = None
        try:
            async with websockets.connect(
                url,
                ping_interval=20,
                ping_timeout=60,
                additional_headers={"User-Agent": "SyncWatch/2.3"},
            ) as ws:
                self._ws = ws

                # Send join message.  The v2 fields are additive and ignored
                # by legacy servers, so one JOIN covers room entry + clock seed.
                join_kwargs = dict(
                    username=username,
                    room=room,
                    password=password,
                    is_host=is_host,
                    proto=MsgType.PROTOCOL_VERSION,
                    caps=_CLIENT_CAPS,
                    client_ts=int(_now_ms()),
                    rtt_ms=int(round(self._rtt_ms)),
                )
                # Send room configuration fields for server mode
                if is_host:
                    join_kwargs["max_users"] = max_users
                    join_kwargs["share_info"] = share_info
                    join_kwargs["features_enabled"] = features_enabled
                    join_kwargs["room_token"] = room_token
                await ws.send(encode(MsgType.JOIN, **join_kwargs))

                self.connected.emit()
                log.info(f"Connected as '{username}'")

                async for raw in ws:
                    if not self._running:
                        break
                    try:
                        msg = decode(raw)
                    except json.JSONDecodeError:
                        log.warning("Received invalid JSON")
                        continue
                    if not isinstance(msg, dict):
                        continue
                    if msg.get("type") == MsgType.BATCH:
                        self._dispatch_batch(msg)
                    else:
                        self._dispatch(msg)

        except websockets.InvalidStatusCode as e:
            self.error_received.emit(f"Connection rejected (HTTP {e.status_code})")
        except websockets.InvalidURI:
            self.error_received.emit("Invalid server URL")
        except ConnectionRefusedError:
            self.error_received.emit("Connection refused - server may be offline")
        except Exception as e:
            self.error_received.emit(f"Connection error: {e}")
        finally:
            self._ws = None
            self._outbox = []
            self._flush_handle = None
            self._server_caps = set()

    # --- Clock synchronization ------------------------------------------------

    def _update_clock_from_msg(self, msg: dict) -> None:
        """Consume a clock sample piggybacked on WELCOME or PONG."""
        server_ts = _as_number(msg.get("server_ts"))
        client_ts = _as_number(msg.get("client_ts"))
        if not server_ts or not client_ts or server_ts <= 0 or client_ts <= 0:
            return
        recv_ms = _now_ms()
        rtt = recv_ms - client_ts
        if rtt < 0 or rtt > 60000:
            return
        offset = server_ts + rtt / 2.0 - recv_ms
        self._last_rtt_ms = float(rtt)
        self._last_clock_offset_ms = float(offset)
        self._clock_samples.append((rtt, offset))
        # The lowest-RTT sample is least distorted by queueing delay.
        best_rtt, best_offset = min(self._clock_samples, key=lambda item: item[0])
        changed = abs(best_rtt - self._rtt_ms) >= 2.0 or abs(best_offset - self._clock_offset_ms) >= 5.0
        self._rtt_ms = best_rtt
        self._clock_offset_ms = best_offset
        if changed:
            try:
                self.latency_updated.emit(int(round(self._rtt_ms)), self._clock_offset_ms)
            except Exception:
                pass

    @property
    def rtt_ms(self) -> float:
        return self._rtt_ms

    @property
    def clock_offset_ms(self) -> float:
        """server_clock_ms - client_clock_ms."""
        return self._clock_offset_ms

    def server_now_ms(self) -> float:
        return _now_ms() + self._clock_offset_ms

    def server_now_sec(self) -> float:
        return self.server_now_ms() / 1000.0

    @property
    def proto_version(self) -> int:
        return self._proto_version

    @property
    def server_capabilities(self) -> set:
        return set(self._server_caps)

    def supports(self, capability: str) -> bool:
        return capability in self._server_caps

    def telemetry_snapshot(self) -> dict:
        """Local-only diagnostics; callers may display/log but never transmit."""
        data = dict(self._stats)
        data.update({
            "rtt_ms": round(self._rtt_ms, 1),
            "clock_offset_ms": round(self._clock_offset_ms, 1),
            "sample_rtt_ms": round(self._last_rtt_ms, 1),
            "sample_clock_offset_ms": round(self._last_clock_offset_ms, 1),
            "proto": self._proto_version,
            "caps": sorted(self._server_caps),
        })
        return data

    # --- Dispatching ----------------------------------------------------------

    def _dispatch_batch(self, msg: dict) -> None:
        """Unwrap a server batch envelope and dispatch each message in order."""
        messages = msg.get("messages")
        if not isinstance(messages, list):
            return
        self._stats["batches_in"] += 1
        for item in messages:
            if not isinstance(item, dict):
                continue
            self._dispatch(item)

    def _dispatch(self, msg: dict):
        """Dispatch a received message to the appropriate signal."""
        msg_type = msg.get("type")
        self._stats["messages_in"] += 1
        log.debug("Received message type: %s", msg_type)

        if msg_type == MsgType.WELCOME:
            self._proto_version = int(_as_number(msg.get("proto")) or 1)
            caps = msg.get("caps")
            if isinstance(caps, list):
                self._server_caps = {str(c) for c in caps if isinstance(c, str)}
            else:
                self._server_caps = set()
            # Legacy servers (including the old France Worker) advertise no caps.
            if self._proto_version >= 2 and not self._server_caps:
                self._server_caps = {"clock", "sched", "batch"}
            self._update_clock_from_msg(msg)
            log.debug("WELCOME users: %s caps=%s", list(msg.get("users", {}).keys()), sorted(self._server_caps))
            self.welcome_received.emit(msg)
        elif msg_type == MsgType.PONG:
            self._update_clock_from_msg(msg)
        elif msg_type == MsgType.USER_JOINED:
            self.user_joined.emit(msg)
        elif msg_type == MsgType.USER_LEFT:
            self.user_left.emit(msg.get("username", ""))
        elif msg_type == MsgType.SYNC:
            self.sync_received.emit(msg)
        elif msg_type == MsgType.CHAT_BROADCAST:
            self.chat_received.emit(msg.get("username", ""), msg.get("message", ""))
        elif msg_type == MsgType.USER_UPDATE:
            self.user_updated.emit(msg)
        elif msg_type == MsgType.KICKED:
            self.kicked.emit(msg.get("reason", ""))
        elif msg_type == MsgType.PERMISSION_UPDATE:
            self.permission_updated.emit(msg)
        elif msg_type == MsgType.CHAT_MUTED:
            self.chat_muted_changed.emit(msg.get("muted", False))
        elif msg_type == MsgType.ALL_READY:
            self.all_ready.emit()
        elif msg_type == MsgType.HOST_TRANSFERRED:
            self.host_transferred.emit(msg.get("new_host", ""))
        elif msg_type == MsgType.CLEANUP_RESPONSE:
            log.info("CLEANUP_RESPONSE: removed=%s online=%s",
                     msg.get("removed"), msg.get("online"))
            self.cleanup_response.emit(msg)
        elif msg_type == MsgType.ERROR:
            self._had_error = True
            self.error_received.emit(msg.get("message", "Unknown error"))

    # --- Outgoing messages ----------------------------------------------------

    def send_state(self, position: float, paused: bool, heartbeat: bool = False):
        # client_ts + rtt_ms ride along with the existing heartbeat message, so
        # clock/RTT measurement adds zero extra incoming server requests.
        self._send(encode(
            MsgType.STATE_UPDATE,
            position=position,
            paused=paused,
            heartbeat=heartbeat,
            client_ts=int(_now_ms()),
            rtt_ms=int(round(self._rtt_ms)),
        ))

    def send_chat(self, message: str):
        self._send(encode(MsgType.CHAT, message=message))

    def send_file_info(self, file_name: str, file_size: int, file_duration: float = 0.0):
        self._send(encode(
            MsgType.FILE_INFO,
            file_name=file_name,
            file_size=file_size,
            file_duration=file_duration,
        ))

    def send_ready(self, is_ready: bool):
        self._send(encode(MsgType.READY, is_ready=is_ready))

    def send_kick(self, target: str, reason: str = ""):
        self._send(encode(MsgType.KICK, target=target, reason=reason))

    def send_make_ready(self, target: str):
        self._send(encode(MsgType.MAKE_READY, target=target))

    def send_make_not_ready(self, target: str):
        self._send(encode(MsgType.MAKE_NOT_READY, target=target))

    def send_mute_chat(self, muted: bool):
        self._send(encode(MsgType.MUTE_CHAT, muted=muted))

    def send_ready_all(self):
        self._send(encode(MsgType.READY_ALL))

    def send_unready_all(self):
        self._send(encode(MsgType.UNREADY_ALL))

    def send_mute_user(self, target: str, muted: bool):
        self._send(encode(MsgType.MUTE_USER, target=target, muted=muted))

    def send_set_permission(self, target: str, permission: str, value: bool):
        self._send(encode(MsgType.SET_PERMISSION, target=target, permission=permission, value=value))

    def send_cleanup_request(self, servers: list):
        """Request a connected server to verify and remove dead servers from GitHub."""
        self._send(encode(MsgType.CLEANUP_REQUEST, servers=servers))

    def _send(self, message: str):
        if self._ws and self._loop and self._running:
            try:
                asyncio.run_coroutine_threadsafe(self._async_send(message), self._loop)
            except RuntimeError:
                # Loop already closed during shutdown.
                pass

    async def _async_send(self, message: str):
        if not self._ws:
            return
        # Batched outgoing envelopes are only used with v2 servers.  They merge
        # closely-spaced events (e.g. ready + chat) into one incoming server
        # request without delaying any single message by more than ~15 ms.
        if self.supports("batch"):
            self._outbox.append(message)
            if self._flush_handle is None or self._flush_handle.done():
                self._flush_handle = asyncio.create_task(self._flush_outbox())
            return
        await self._write_raw(message)

    @staticmethod
    def _restamp_heartbeat(message: str) -> str:
        """Refresh a heartbeat's client_ts at flush time.

        Heartbeats wait up to ~15 ms in the outgoing batch window; stamping
        them when they are actually written keeps WebSocket RTT measurements
        and the clock offset sample accurate.
        """
        try:
            obj = json.loads(message)
        except Exception:
            return message
        if (
            isinstance(obj, dict)
            and obj.get("type") == MsgType.STATE_UPDATE
            and obj.get("heartbeat")
            and "client_ts" in obj
        ):
            obj["client_ts"] = int(_now_ms())
            return json.dumps(obj)
        return message

    async def _flush_outbox(self):
        try:
            await asyncio.sleep(_OUTBATCH_WINDOW_S)
        except asyncio.CancelledError:
            return
        self._flush_handle = None
        items = self._outbox
        self._outbox = []
        if not items:
            return
        items = [self._restamp_heartbeat(item) for item in items]
        if len(items) == 1:
            payload = items[0]
        else:
            payload = '{"type": "batch", "messages": [' + ", ".join(items) + "]}"
            self._stats["batches_out"] += 1
        await self._write_raw(payload)

    async def _write_raw(self, payload: str):
        if self._ws:
            try:
                await self._ws.send(payload)
                self._stats["messages_out"] += 1
            except Exception as e:
                log.error(f"Failed to send message: {e}")

    def disconnect(self):
        """Disconnect from the server."""
        self._running = False
        if self._ws and self._loop:
            try:
                asyncio.run_coroutine_threadsafe(self._close(), self._loop)
            except RuntimeError:
                pass

    async def _close(self):
        if self._ws:
            try:
                await self._ws.close()
            except Exception:
                pass

    @property
    def is_connected(self) -> bool:
        return self._ws is not None and self._running
