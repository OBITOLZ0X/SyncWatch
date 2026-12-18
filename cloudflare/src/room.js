// Room state machine — direct port of the Room class in server/server.py.
// Protocol v2 fields are additive so legacy clients keep working unchanged.
import { MsgType, encode, PROTOCOL_VERSION, SERVER_CAPABILITIES } from './protocol.js';

const BATCH_WINDOW_MS = 20;
const CLIENT_QUEUE_LIMIT = 256;
const DRIFT_THRESHOLD_S = 0.75;
const DRIFT_COOLDOWN_S = 4.0;

export function nowSec() {
  return Date.now() / 1000;
}

export function serverNowMs() {
  return Date.now();
}

export function toInt(value, fallback = 0) {
  const n = Number(value);
  return Number.isFinite(n) ? Math.trunc(n) : fallback;
}

export function toFloat(value, fallback = 0.0) {
  if (value === null || value === undefined || typeof value === 'boolean') return fallback;
  const n = Number(value);
  return Number.isFinite(n) ? n : fallback;
}

function toStr(value, fallback = '') {
  return value === undefined || value === null ? fallback : String(value);
}

function safeSend(ws, message) {
  try {
    ws.send(message);
    return true;
  } catch {
    return false;
  }
}

function safeClose(ws) {
  try {
    ws.close();
  } catch {
    // already closed
  }
}

function messageType(raw) {
  const prefix = '{"type":"';
  if (typeof raw === 'string' && raw.startsWith(prefix)) {
    const end = raw.indexOf('"', prefix.length);
    if (end > 0) return raw.slice(prefix.length, end);
  }
  try {
    return String(JSON.parse(raw)?.type || '');
  } catch {
    return '';
  }
}

function createUser(username, isHost, featuresEnabled) {
  return {
    username,
    is_host: isHost,
    is_ready: false,
    file_name: '',
    file_size: 0,
    file_duration: 0.0,
    join_time: nowSec(),
    permissions: {
      chat: true,
      kick: isHost ? true : !!featuresEnabled,
      make_ready: isHost ? true : !!featuresEnabled,
      mute_user: isHost ? true : !!featuresEnabled,
    },
  };
}

function userToDict(user) {
  return {
    username: user.username,
    is_host: user.is_host,
    is_ready: user.is_ready,
    file_name: user.file_name,
    file_size: user.file_size,
    file_duration: user.file_duration,
    permissions: { ...user.permissions },
  };
}

/**
 * Per-client outbound queue with coalescing + optional batching.
 * Incoming client requests are unchanged; bursty broadcasts to v2 clients are
 * merged into a single outgoing `batch` frame and stale pending sync/pong
 * messages are replaced so slow clients cannot stall the room.
 */
class ClientSession {
  constructor(room, username, ws, caps, rttMs) {
    this.room = room;
    this.username = username;
    this.ws = ws;
    this.caps = new Set(
      Array.isArray(caps) ? caps.filter((c) => typeof c === 'string') : [],
    );
    this.batchEnabled = this.caps.has('batch');
    this.rttMs = Math.max(0, Math.min(5000, toFloat(rttMs, 0.0)));
    /** @type {Array<[string, string]>} */
    this.queue = [];
    this.closed = false;
    this.started = false;
    this.flushTimer = null;
    this.closeWhenDrained = false;
    this.sentMessages = 0;
    this.sentBatches = 0;
  }

  start() {
    this.started = true;
    if (this.queue.length) this._scheduleFlush();
  }

  enqueue(message, msgType = null) {
    if (this.closed) return;
    const mtype = msgType || messageType(message);
    if (mtype === MsgType.SYNC || mtype === MsgType.PONG) {
      // Only replace the tail entry: an earlier SYNC/PONG may be causally
      // ordered before ALL_READY/USER_UPDATE/CHAT (playing SYNC -> ALL_READY,
      // then a quick pause SYNC). Replacing it in place would reorder events.
      const tail = this.queue[this.queue.length - 1];
      if (tail && tail[0] === mtype) {
        tail[1] = message;
        this._scheduleFlush();
        return;
      }
    }
    if (this.queue.length >= CLIENT_QUEUE_LIMIT) {
      let removed = false;
      for (let i = 0; i < this.queue.length; i++) {
        const qt = this.queue[i][0];
        if (qt === MsgType.SYNC || qt === MsgType.PONG) {
          this.queue.splice(i, 1);
          removed = true;
          break;
        }
      }
      if (!removed) {
        this.closeWhenDrained = true;
        if (this.queue.length >= CLIENT_QUEUE_LIMIT) this.queue.shift();
      }
    }
    this.queue.push([mtype, message]);
    this._scheduleFlush();
  }

  kick(message) {
    this.closeWhenDrained = true;
    this.enqueue(message, MsgType.KICKED);
  }

  shutdown() {
    this.closed = true;
    if (this.flushTimer) {
      clearTimeout(this.flushTimer);
      this.flushTimer = null;
    }
    this.queue.length = 0;
  }

  _scheduleFlush() {
    if (!this.started || this.closed || this.flushTimer) return;
    if (!this.batchEnabled) {
      this._flush();
      return;
    }
    // Short collection window turns a burst (e.g. sync + chat) into one
    // outgoing frame without increasing incoming server requests.
    this.flushTimer = setTimeout(() => {
      this.flushTimer = null;
      this._flush();
    }, BATCH_WINDOW_MS);
  }

  _sendPayload(payload) {
    try {
      this.ws.send(payload);
      this.sentMessages++;
      return true;
    } catch {
      this.closed = true;
      safeClose(this.ws);
      return false;
    }
  }

  _closeIfDrained() {
    if (!this.closeWhenDrained || this.queue.length > 0) return;
    this.closed = true;
    safeClose(this.ws);
  }

  _flush() {
    if (this.closed) return;
    if (this.batchEnabled) {
      const items = this.queue.splice(0, this.queue.length);
      if (items.length === 0) return;
      let payload;
      if (items.length === 1) {
        payload = items[0][1];
      } else {
        payload = '{"type":"batch","messages":[' + items.map((it) => it[1]).join(',') + ']}';
        this.sentBatches++;
      }
      if (this._sendPayload(payload)) this._closeIfDrained();
    } else {
      while (this.queue.length > 0 && !this.closed) {
        const [, raw] = this.queue.shift();
        if (!this._sendPayload(raw)) break;
        this._closeIfDrained();
      }
    }
  }
}

/**
 * A single synchronized room within the multi-room server.
 */
export class Room {
  constructor({
    roomName,
    password = '',
    maxUsers = 10,
    hostUsername = 'Host',
    shareInfo = true,
    featuresEnabled = false,
    roomToken = '',
    server = null,
  }) {
    this.roomName = roomName;
    this.password = password;
    this.maxUsers = maxUsers;
    this.hostUsername = hostUsername;
    this.shareInfo = shareInfo;
    this.featuresEnabled = featuresEnabled;
    this.roomToken = roomToken;

    this.position = 0.0;
    this.paused = true;
    this.lastUpdateTime = nowSec();
    this.setBy = hostUsername;
    this.stateSeq = 1;
    this.playAtMs = 0;

    /** @type {Map<string, ReturnType<typeof createUser>>} */
    this.users = new Map();
    /** @type {Map<string, WebSocket>} */
    this.connections = new Map();
    /** @type {Map<string, ClientSession>} */
    this.sessions = new Map();

    this.hostFileName = '';
    this.hostFileSize = 0;
    this.chatMuted = false;

    this.server = server;
    /** @type {Map<string, number>} */
    this.lastDriftCorrection = new Map();
  }

  getCurrentPosition() {
    return this.getCurrentPositionAt(nowSec());
  }

  getCurrentPositionAt(nowSecValue) {
    if (!this.paused) {
      return this.position + Math.max(0.0, nowSecValue - this.lastUpdateTime);
    }
    return this.position;
  }

  _adaptiveLeadMs() {
    let maxRtt = 0.0;
    for (const session of this.sessions.values()) {
      if (!session.closed) maxRtt = Math.max(maxRtt, session.rttMs);
    }
    return Math.trunc(Math.max(120.0, Math.min(650.0, 90.0 + maxRtt * 0.8)));
  }

  _makeSyncFields(setBy, nowMsValue = null) {
    const tsMs = nowMsValue === null || nowMsValue === undefined ? serverNowMs() : nowMsValue;
    return {
      position: this.getCurrentPositionAt(tsMs / 1000.0),
      paused: this.paused,
      set_by: setBy,
      server_ts: tsMs,
      seq: this.stateSeq,
      play_at: !this.paused && this.playAtMs ? this.playAtMs : 0,
    };
  }

  _nextSeq() {
    this.stateSeq += 1;
    return this.stateSeq;
  }

  _markPaused(setBy = 'System') {
    if (!this.paused) this.position = this.getCurrentPosition();
    this.paused = true;
    this.lastUpdateTime = nowSec();
    this.playAtMs = 0;
    this.setBy = setBy;
  }

  _markPlaying(startPosition, setBy) {
    const nowMs = serverNowMs();
    this.position = Math.max(0.0, toFloat(startPosition, 0.0));
    this.paused = false;
    this.lastUpdateTime = nowMs / 1000.0;
    this.playAtMs = nowMs + this._adaptiveLeadMs();
    this.setBy = setBy;
  }

  _broadcastState(setBy, exclude = null, bumpSeq = true, echoV2Actor = false) {
    if (bumpSeq) this._nextSeq();
    const fields = this._makeSyncFields(setBy);
    const message = encode(MsgType.SYNC, fields);
    if (exclude === null || exclude === undefined) {
      this.broadcast(message);
      return;
    }
    // Legacy clients keep the old "sender is excluded" behaviour. v2 clients
    // need the authoritative SYNC even for their own action (seq/play_at).
    const msgType = MsgType.SYNC;
    for (const [name, session] of [...this.sessions.entries()]) {
      if (session.closed) continue;
      if (name === exclude && !(echoV2Actor && session.caps.has('sched'))) continue;
      session.enqueue(message, msgType);
    }
  }

  _enqueueTo(username, message, msgType = null) {
    const session = this.sessions.get(username);
    if (session) session.enqueue(message, msgType);
  }

  _sendPong(username, clientTs) {
    if (clientTs === undefined || clientTs === null) return;
    const session = this.sessions.get(username);
    if (!session) return;
    session.enqueue(
      encode(MsgType.PONG, {
        client_ts: clientTs,
        server_ts: serverNowMs(),
        rtt_ms: Math.round(session.rttMs),
      }),
      MsgType.PONG,
    );
  }

  _noteClientStats(username, msg) {
    const session = this.sessions.get(username);
    if (!session) return;
    if (Object.prototype.hasOwnProperty.call(msg, 'rtt_ms')) {
      session.rttMs = Math.max(0.0, Math.min(5000.0, toFloat(msg.rtt_ms, session.rttMs)));
    }
  }

  /**
   * Handle a new user joining this room: validate, register, run the message
   * loop until the socket closes, then clean up.
   * Returns true when the user was registered.
   */
  async handleConnection(ws, reader, username, password, isHost, clientInfo = {}) {
    let registered = false;
    let session = null;
    try {
      // Validate
      if (!username) {
        safeSend(ws, encode(MsgType.ERROR, { message: 'Username is required' }));
        return false;
      }
      if (this.password && password !== this.password) {
        safeSend(ws, encode(MsgType.ERROR, { message: 'Invalid room password' }));
        return false;
      }
      if (this.users.size >= this.maxUsers) {
        safeSend(ws, encode(MsgType.ERROR, { message: 'Room is full' }));
        return false;
      }
      if (this.users.has(username)) {
        safeSend(ws, encode(MsgType.ERROR, { message: 'Username already taken' }));
        return false;
      }

      const info = clientInfo || {};
      const user = createUser(username, isHost, this.featuresEnabled);
      this.users.set(username, user);
      this.connections.set(username, ws);
      session = new ClientSession(this, username, ws, info.caps, info.rtt_ms);
      this.sessions.set(username, session);
      registered = true;

      console.log(`[${this.roomName}] User '${username}' joined — total: ${this.users.size}`);

      // Send welcome (direct, before queuing so it is always the first frame).
      const userList = {};
      for (const [name, u] of this.users) userList[name] = userToDict(u);
      const tsMs = serverNowMs();
      const welcome = {
        room: this.roomName,
        host: this.hostUsername,
        users: userList,
        position: this.getCurrentPositionAt(tsMs / 1000.0),
        paused: this.paused,
        host_file_name: this.hostFileName,
        host_file_size: this.hostFileSize,
        share_info: this.shareInfo,
        features_enabled: this.featuresEnabled,
        chat_muted: this.chatMuted,
        proto: PROTOCOL_VERSION,
        caps: SERVER_CAPABILITIES,
        server_ts: tsMs,
        seq: this.stateSeq,
        play_at: !this.paused && this.playAtMs ? this.playAtMs : 0,
      };
      if (info.client_ts !== undefined && info.client_ts !== null) {
        welcome.client_ts = info.client_ts;
      }
      safeSend(ws, encode(MsgType.WELCOME, welcome));
      session.start();

      // Notify others
      this.broadcast(encode(MsgType.USER_JOINED, { username, user: userToDict(user) }), username);

      console.log(`[${this.roomName}] User '${username}' joined successfully`);

      // If others exist, pause for new user
      if (this.users.size > 1) {
        user.is_ready = false;
        this._markPaused('System');
        this._nextSeq();

        this.broadcast(
          encode(MsgType.USER_UPDATE, {
            username,
            user: userToDict(user),
            host_file_name: this.hostFileName,
            host_file_size: this.hostFileSize,
          }),
        );
        this._broadcastState('System', null, false);
        this.broadcast(
          encode(MsgType.CHAT_BROADCAST, {
            username: 'System',
            message: `${username} joined — waiting for them to get ready.`,
          }),
        );
      }

      // Message loop
      while (true) {
        const item = await reader.next();
        if (item.done) break;
        try {
          const msg = JSON.parse(item.value);
          if (msg && typeof msg === 'object' && !Array.isArray(msg)) {
            if (msg.type === MsgType.BATCH) {
              const items = msg.messages;
              if (Array.isArray(items)) {
                for (const sub of items.slice(0, 64)) {
                  if (sub && typeof sub === 'object' && !Array.isArray(sub)) {
                    await this.handleMessage(username, sub);
                  }
                }
              }
            } else {
              await this.handleMessage(username, msg);
            }
          }
        } catch (e) {
          if (e instanceof SyntaxError) {
            console.warn(`[${this.roomName}] Invalid JSON from '${username}'`);
          } else {
            console.error(
              `[${this.roomName}] Error handling message from '${username}':`,
              e?.message || e,
            );
          }
        }
      }
      return true;
    } finally {
      if (session) {
        session.shutdown();
        this.sessions.delete(username);
      }
      if (registered && this.users.has(username)) {
        this.handleDisconnect(username);
      }
    }
  }

  handleDisconnect(username) {
    const wasHost = username === this.hostUsername;
    this.users.delete(username);
    this.connections.delete(username);

    this._markPaused('System');
    this._nextSeq();

    // Host transfer: if the host left, give host to the longest-connected user
    if (wasHost && this.users.size > 0) {
      let newHostName = null;
      let newHostUser = null;
      for (const [name, u] of this.users) {
        if (!newHostUser || u.join_time < newHostUser.join_time) {
          newHostName = name;
          newHostUser = u;
        }
      }
      newHostUser.is_host = true;
      newHostUser.permissions.kick = true;
      newHostUser.permissions.make_ready = true;
      newHostUser.permissions.mute_user = true;
      this.hostUsername = newHostName;
      this.setBy = newHostName;
      console.log(
        `[${this.roomName}] Host transferred to '${newHostName}' (was '${username}')`,
      );

      // Notify everyone about new host, include room_token for the new host
      this.broadcast(
        encode(MsgType.USER_UPDATE, {
          username: newHostName,
          user: userToDict(newHostUser),
          room_token: this.roomToken,
        }),
      );
      this.broadcast(
        encode(MsgType.CHAT_BROADCAST, {
          username: 'System',
          message: `Host left — ${newHostName} is now the new host.`,
        }),
      );
    }

    this.broadcast(encode(MsgType.USER_LEFT, { username }));
    this._broadcastState('System', null, false);
    this.broadcast(
      encode(MsgType.CHAT_BROADCAST, {
        username: 'System',
        message: `${username} left the room`,
      }),
    );
    console.log(`[${this.roomName}] User '${username}' left`);
  }

  async handleMessage(username, msg) {
    const msgType = msg.type;
    const user = this.users.get(username);
    if (!user) return;
    this._noteClientStats(username, msg);

    switch (msgType) {
      case MsgType.STATE_UPDATE:
        this._handleStateUpdate(username, user, msg);
        break;
      case MsgType.CHAT:
        this._handleChat(username, user, msg);
        break;
      case MsgType.FILE_INFO:
        this._handleFileInfo(username, user, msg);
        break;
      case MsgType.READY:
        this._handleReady(username, user, msg);
        break;
      case MsgType.KICK:
        this._handleKick(username, msg);
        break;
      case MsgType.SET_PERMISSION:
        this._handleSetPermission(username, msg);
        break;
      case MsgType.MAKE_READY:
        this._handleMakeReady(username, user, msg);
        break;
      case MsgType.MAKE_NOT_READY:
        this._handleMakeNotReady(username, user, msg);
        break;
      case MsgType.MUTE_CHAT:
        this._handleMuteChat(username, msg);
        break;
      case MsgType.MUTE_USER:
        this._handleMuteUser(username, msg);
        break;
      case MsgType.READY_ALL:
        this._handleReadyAll(username);
        break;
      case MsgType.UNREADY_ALL:
        this._handleUnreadyAll(username);
        break;
      case MsgType.CLEANUP_REQUEST:
        await this._handleCleanupRequest(username, msg);
        break;
      default:
        break;
    }
  }

  // ── Message handlers (mirrors server/server.py) ──

  _handleStateUpdate(username, user, msg) {
    const isHost = username === this.hostUsername;
    const isPause = msg.paused !== undefined ? !!msg.paused : this.paused;
    const rawPosition = msg.position !== undefined ? Number(msg.position) : this.position;
    const newPosition = Number.isFinite(rawPosition) ? rawPosition : this.position;
    const isHeartbeat = msg.heartbeat !== undefined ? !!msg.heartbeat : false;

    if (isHeartbeat) {
      // Piggyback the clock reply onto the existing heartbeat (outgoing only).
      this._sendPong(username, msg.client_ts);
      const nowS = nowSec();
      if (isHost) {
        const wasPaused = this.paused;
        this.position = newPosition;
        this.paused = isPause;
        this.lastUpdateTime = nowS;
        this.setBy = username;
        this._nextSeq();
        if (isPause) {
          this.playAtMs = 0;
        } else if (wasPaused) {
          // Host resumed playback: schedule a synchronized start.
          this.playAtMs = serverNowMs() + this._adaptiveLeadMs();
          this._broadcastState(username, username, false, true);
        }
      } else if (!isPause && !this.paused) {
        const nowMs = serverNowMs();
        if (this.playAtMs && nowMs < this.playAtMs) return;
        const expected = this.getCurrentPositionAt(nowMs / 1000.0);
        const drift = Math.abs(newPosition - expected);
        const lastCorr = this.lastDriftCorrection.get(username) || 0;
        if (drift > DRIFT_THRESHOLD_S && nowS - lastCorr > DRIFT_COOLDOWN_S) {
          this.lastDriftCorrection.set(username, nowS);
          const fields = this._makeSyncFields('System', nowMs);
          fields.position = expected;
          this._enqueueTo(username, encode(MsgType.SYNC, fields), MsgType.SYNC);
        }
      }
      return;
    }

    const oldPaused = this.paused;
    const nowMs = serverNowMs();
    const oldPosition = this.getCurrentPositionAt(nowMs / 1000.0);
    const pausedChanged = isPause !== oldPaused;
    const seeked = Math.abs(newPosition - oldPosition) > 2.0;

    // Non-host timestamp-only updates must never overwrite the room timeline.
    if (!isHost && !pausedChanged && !seeked) return;

    if (isPause && pausedChanged) {
      user.is_ready = false;
      this.broadcast(encode(MsgType.USER_UPDATE, { username, user: userToDict(user) }));
    }

    let becameAllReady = false;
    if (!isPause && pausedChanged) {
      const notReadyUsers = [...this.users.entries()]
        .filter(([, u]) => !u.is_ready)
        .map(([n]) => n);
      if (notReadyUsers.length === 0) {
        // everyone ready — continue
      } else if (notReadyUsers.length === 1 && notReadyUsers[0] === username) {
        user.is_ready = true;
        this.broadcast(encode(MsgType.USER_UPDATE, { username, user: userToDict(user) }));
        becameAllReady = [...this.users.values()].every((u) => u.is_ready);
      } else {
        this._markPaused('System');
        this._nextSeq();
        this._broadcastState('System', null, false);
        return;
      }
    }

    if (!isPause && ![...this.users.values()].every((u) => u.is_ready)) {
      this._markPaused('System');
      this._nextSeq();
      this._broadcastState('System', null, false);
      return;
    }

    const nowS = nowSec();
    if (!pausedChanged && !seeked) {
      // Host timestamp refresh only; keep the room timeline anchored.
      if (isHost) {
        this.position = newPosition;
        this.paused = isPause;
        this.lastUpdateTime = nowS;
        this.playAtMs = isPause ? 0 : this.playAtMs;
        this.setBy = username;
        this._nextSeq();
      }
      return;
    }

    if (isPause) {
      this.paused = true;
      this.position = newPosition;
      this.lastUpdateTime = nowS;
      this.playAtMs = 0;
      this.setBy = username;
    } else {
      this._markPlaying(newPosition, username);
    }

    this._nextSeq();
    this._broadcastState(username, username, false, true);
    if (becameAllReady) {
      // SYNC is queued before ALL_READY so v2 clients arm their start time.
      this.broadcast(encode(MsgType.ALL_READY));
    }

    if (seeked) {
      this.broadcast(
        encode(MsgType.CHAT_BROADCAST, {
          username: 'System',
          message: `${username} seeked to ${Room._fmtTime(newPosition)}`,
        }),
      );
    }
    if (pausedChanged) {
      const action = isPause ? 'paused' : 'resumed playback';
      this.broadcast(
        encode(MsgType.CHAT_BROADCAST, { username: 'System', message: `${username} ${action}` }),
      );
    }
  }

  _handleChat(username, user, msg) {
    const isHost = username === this.hostUsername;
    if (!isHost && !user.permissions.chat) return;
    if (!isHost && this.chatMuted) return;
    const message = toStr(msg.message, '').slice(0, 500);
    if (message.trim()) {
      this.broadcast(encode(MsgType.CHAT_BROADCAST, { username, message }));
    }
  }

  _handleFileInfo(username, user, msg) {
    const oldFile = user.file_name;
    user.file_name = toStr(msg.file_name, '');
    user.file_size = toInt(msg.file_size, 0);
    user.file_duration = toFloat(msg.file_duration, 0.0);
    user.is_ready = false;

    if (username === this.hostUsername) {
      this.hostFileName = user.file_name;
      this.hostFileSize = user.file_size;
    }

    this.broadcast(
      encode(MsgType.USER_UPDATE, {
        username,
        user: userToDict(user),
        host_file_name: this.hostFileName,
        host_file_size: this.hostFileSize,
      }),
    );

    this._markPaused('System');
    this._nextSeq();
    this._broadcastState('System', null, false);

    if (!user.file_name) {
      this.broadcast(
        encode(MsgType.CHAT_BROADCAST, { username: 'System', message: `${username} closed VLC.` }),
      );
    } else if (oldFile) {
      this.broadcast(
        encode(MsgType.CHAT_BROADCAST, {
          username: 'System',
          message: `${username} changed their file to: ${user.file_name}`,
        }),
      );
    } else {
      this.broadcast(
        encode(MsgType.CHAT_BROADCAST, {
          username: 'System',
          message: `${username} loaded: ${user.file_name}`,
        }),
      );
    }
  }

  _autoPlayIfAllReady() {
    if (this.users.size === 0) return;
    if (![...this.users.values()].every((u) => u.is_ready)) return;
    if (this.paused) {
      this._markPlaying(this.position, 'System');
      this._nextSeq();
      // SYNC first so v2 clients arm their scheduled start before ALL_READY.
      this._broadcastState('System', null, false);
    }
    this.broadcast(encode(MsgType.ALL_READY));
  }

  _handleReady(username, user, msg) {
    const wasReady = user.is_ready;
    user.is_ready = msg.is_ready !== undefined ? !!msg.is_ready : false;
    this.broadcast(encode(MsgType.USER_UPDATE, { username, user: userToDict(user) }));
    if (wasReady && !user.is_ready) {
      this._markPaused('System');
      this._nextSeq();
      this._broadcastState('System', null, false);
      this.broadcast(
        encode(MsgType.CHAT_BROADCAST, {
          username: 'System',
          message: `${username} is no longer ready — paused.`,
        }),
      );
    }
    this._autoPlayIfAllReady();
  }

  _handleKick(username, msg) {
    const isHost = username === this.hostUsername;
    const user = this.users.get(username);
    if (!isHost && (!user || !user.permissions.kick)) return;
    const target = toStr(msg.target, '');
    if (this.connections.has(target) && target !== this.hostUsername) {
      const reason = msg.reason !== undefined ? toStr(msg.reason, '') : `Kicked by ${username}`;
      const message = encode(MsgType.KICKED, { reason });
      const session = this.sessions.get(target);
      if (session) {
        session.kick(message);
      } else {
        const targetWs = this.connections.get(target);
        if (targetWs) {
          safeSend(targetWs, message);
          safeClose(targetWs);
        }
      }
    }
  }

  _handleSetPermission(username, msg) {
    if (username !== this.hostUsername) return;
    const target = toStr(msg.target, '');
    const permission = toStr(msg.permission, '');
    const value = msg.value !== undefined ? !!msg.value : true;
    const targetUser = this.users.get(target);
    if (targetUser && ['chat', 'kick', 'make_ready', 'mute_user'].includes(permission)) {
      targetUser.permissions[permission] = value;
      this.broadcast(
        encode(MsgType.PERMISSION_UPDATE, {
          username: target,
          permission,
          value,
          permissions: { ...targetUser.permissions },
        }),
      );
    }
  }

  _handleMakeReady(username, user, msg) {
    const isHost = username === this.hostUsername;
    if (!isHost && (!user || !user.permissions.make_ready)) return;
    const target = toStr(msg.target, '');
    const targetUser = this.users.get(target);
    if (!targetUser || target === this.hostUsername) return;
    if (!targetUser.file_name) return;
    targetUser.is_ready = true;
    this.broadcast(encode(MsgType.USER_UPDATE, { username: target, user: userToDict(targetUser) }));
    this.broadcast(
      encode(MsgType.CHAT_BROADCAST, {
        username: 'System',
        message: `${username} marked ${target} as ready.`,
      }),
    );
    this._autoPlayIfAllReady();
  }

  _handleMakeNotReady(username, user, msg) {
    const isHost = username === this.hostUsername;
    if (!isHost && (!user || !user.permissions.make_ready)) return;
    const target = toStr(msg.target, '');
    const targetUser = this.users.get(target);
    if (!targetUser || target === this.hostUsername) return;
    targetUser.is_ready = false;
    this.broadcast(encode(MsgType.USER_UPDATE, { username: target, user: userToDict(targetUser) }));
    this.broadcast(
      encode(MsgType.CHAT_BROADCAST, {
        username: 'System',
        message: `${username} marked ${target} as not ready.`,
      }),
    );
    this._markPaused('System');
    this._nextSeq();
    this._broadcastState('System', null, false);
  }

  _handleMuteChat(username, msg) {
    if (username !== this.hostUsername) return;
    this.chatMuted = msg.muted !== undefined ? !!msg.muted : true;
    this.broadcast(encode(MsgType.CHAT_MUTED, { muted: this.chatMuted }));
    const state = this.chatMuted ? 'muted' : 'unmuted';
    this.broadcast(
      encode(MsgType.CHAT_BROADCAST, { username: 'System', message: `Host ${state} the chat.` }),
    );
  }

  _handleMuteUser(username, msg) {
    const isHost = username === this.hostUsername;
    const user = this.users.get(username);
    if (!isHost && (!user || !user.permissions.mute_user)) return;
    const target = toStr(msg.target, '');
    const targetUser = this.users.get(target);
    if (!targetUser || target === this.hostUsername) return;
    const muted = msg.muted !== undefined ? !!msg.muted : true;
    targetUser.permissions.chat = !muted;
    this.broadcast(
      encode(MsgType.PERMISSION_UPDATE, {
        username: target,
        permission: 'chat',
        value: !muted,
        permissions: { ...targetUser.permissions },
      }),
    );
    const state = muted ? 'muted' : 'unmuted';
    this.broadcast(
      encode(MsgType.CHAT_BROADCAST, {
        username: 'System',
        message: `${username} ${state} ${target}.`,
      }),
    );
  }

  _handleReadyAll(username) {
    if (username !== this.hostUsername) return;
    if (this.users.size === 0) return;

    let referenceFile = null;
    let referenceSize = null;
    for (const u of this.users.values()) {
      if (!u.file_name) return;
      if (referenceFile === null) {
        referenceFile = u.file_name;
        referenceSize = u.file_size;
      } else if (u.file_name !== referenceFile || u.file_size !== referenceSize) {
        return;
      }
    }

    for (const [uname, u] of this.users) {
      u.is_ready = true;
      this.broadcast(encode(MsgType.USER_UPDATE, { username: uname, user: userToDict(u) }));
    }
    this.broadcast(
      encode(MsgType.CHAT_BROADCAST, {
        username: 'System',
        message: 'Host marked all users as ready.',
      }),
    );
    this._autoPlayIfAllReady();
  }

  _handleUnreadyAll(username) {
    if (username !== this.hostUsername) return;
    for (const [uname, u] of this.users) {
      if (uname !== this.hostUsername) {
        u.is_ready = false;
        this.broadcast(encode(MsgType.USER_UPDATE, { username: uname, user: userToDict(u) }));
      }
    }
    this._markPaused('System');
    this._nextSeq();
    this._broadcastState('System', null, false);
    this.broadcast(
      encode(MsgType.CHAT_BROADCAST, {
        username: 'System',
        message: 'Host marked all users as not ready.',
      }),
    );
  }

  async _handleCleanupRequest(username, msg) {
    if (username !== this.hostUsername) return;
    if (!this.server) {
      this._enqueueTo(
        username,
        encode(MsgType.CLEANUP_RESPONSE, {
          removed: 0,
          online: 0,
          error: 'Server has no GitHub token',
        }),
        MsgType.CLEANUP_RESPONSE,
      );
      return;
    }

    console.log(`[${this.roomName}] Host '${username}' requested server cleanup`);
    let result;
    try {
      result = await this.server.cleanupDeadServers();
    } catch (e) {
      result = { removed: 0, online: 0, error: String(e?.message || e) };
    }
    this._enqueueTo(
      username,
      encode(MsgType.CLEANUP_RESPONSE, result),
      MsgType.CLEANUP_RESPONSE,
    );
  }

  broadcast(message, exclude = null) {
    if (this.sessions.size === 0) return;
    const msgType = messageType(message);
    for (const [name, session] of [...this.sessions.entries()]) {
      if (name === exclude || session.closed) continue;
      session.enqueue(message, msgType);
    }
  }

  static _fmtTime(seconds) {
    const s = Math.trunc(seconds);
    const h = Math.floor(s / 3600);
    const r = s % 3600;
    const m = Math.floor(r / 60);
    const sec = r % 60;
    const mm = String(m).padStart(2, '0');
    const ss = String(sec).padStart(2, '0');
    return h ? `${h}:${mm}:${ss}` : `${m}:${ss}`;
  }
}
