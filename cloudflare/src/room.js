// Room state machine — direct port of the Room class in "server host/server.py".
import { MsgType, encode } from './protocol.js';

export function nowSec() {
  return Date.now() / 1000;
}

export function toInt(value, fallback = 0) {
  const n = Number(value);
  return Number.isFinite(n) ? Math.trunc(n) : fallback;
}

export function toFloat(value, fallback = 0.0) {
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

    /** @type {Map<string, ReturnType<typeof createUser>>} */
    this.users = new Map();
    /** @type {Map<string, WebSocket>} */
    this.connections = new Map();

    this.hostFileName = '';
    this.hostFileSize = 0;
    this.chatMuted = false;

    this.server = server;
    /** @type {Map<string, number>} */
    this.lastDriftCorrection = new Map();
  }

  getCurrentPosition() {
    if (!this.paused) {
      return this.position + (nowSec() - this.lastUpdateTime);
    }
    return this.position;
  }

  /**
   * Handle a new user joining this room: validate, register, run the message
   * loop until the socket closes, then clean up.
   * Returns true when the user was registered.
   */
  async handleConnection(ws, reader, username, password, isHost) {
    let registered = false;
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

      const user = createUser(username, isHost, this.featuresEnabled);
      this.users.set(username, user);
      this.connections.set(username, ws);
      registered = true;

      console.log(`[${this.roomName}] User '${username}' joined — total: ${this.users.size}`);

      // Send welcome
      const userList = {};
      for (const [name, u] of this.users) userList[name] = userToDict(u);
      safeSend(
        ws,
        encode(MsgType.WELCOME, {
          room: this.roomName,
          host: this.hostUsername,
          users: userList,
          position: this.getCurrentPosition(),
          paused: this.paused,
          host_file_name: this.hostFileName,
          host_file_size: this.hostFileSize,
          share_info: this.shareInfo,
          features_enabled: this.featuresEnabled,
          chat_muted: this.chatMuted,
        }),
      );

      // Notify others
      this.broadcast(
        encode(MsgType.USER_JOINED, { username, user: userToDict(user) }),
        username,
      );

      console.log(`[${this.roomName}] User '${username}' joined successfully`);

      // If others exist, pause for new user
      if (this.users.size > 1) {
        user.is_ready = false;
        this.paused = true;
        this.position = this.getCurrentPosition();
        this.lastUpdateTime = nowSec();
        this.setBy = 'System';

        this.broadcast(
          encode(MsgType.USER_UPDATE, {
            username,
            user: userToDict(user),
            host_file_name: this.hostFileName,
            host_file_size: this.hostFileSize,
          }),
        );
        this.broadcast(
          encode(MsgType.SYNC, { position: this.position, paused: true, set_by: 'System' }),
        );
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
            await this.handleMessage(username, msg);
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
      if (registered && this.users.has(username)) {
        this.handleDisconnect(username);
      }
    }
  }

  handleDisconnect(username) {
    const wasHost = username === this.hostUsername;
    this.users.delete(username);
    this.connections.delete(username);

    // Same ordering as the Python server: pause first, then snapshot position.
    this.paused = true;
    this.position = this.getCurrentPosition();
    this.lastUpdateTime = nowSec();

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
    this.broadcast(
      encode(MsgType.SYNC, { position: this.position, paused: true, set_by: 'System' }),
    );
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

  // ── Message handlers (same logic as server host/server.py) ──

  _handleStateUpdate(username, user, msg) {
    const isPause = msg.paused !== undefined ? !!msg.paused : this.paused;
    const rawPosition = msg.position !== undefined ? Number(msg.position) : this.position;
    const newPosition = Number.isFinite(rawPosition) ? rawPosition : this.position;
    const isHeartbeat = msg.heartbeat !== undefined ? !!msg.heartbeat : false;

    if (isHeartbeat) {
      if (username === this.hostUsername) {
        this.position = newPosition;
        this.paused = isPause;
        this.lastUpdateTime = nowSec();
      } else if (!isPause && !this.paused) {
        const expected = this.getCurrentPosition();
        const drift = Math.abs(newPosition - expected);
        const now = nowSec();
        const lastCorr = this.lastDriftCorrection.get(username) || 0;
        if (drift > 2.0 && now - lastCorr > 5.0) {
          this.lastDriftCorrection.set(username, now);
          const ws = this.connections.get(username);
          if (ws) {
            safeSend(ws, encode(MsgType.SYNC, { position: expected, paused: false, set_by: 'System' }));
          }
        }
      }
      return;
    }

    const oldPaused = this.paused;
    const oldPosition = this.getCurrentPosition();
    const pausedChanged = isPause !== oldPaused;
    const seeked = Math.abs(newPosition - oldPosition) > 2.0;

    if (isPause && pausedChanged) {
      user.is_ready = false;
      this.broadcast(encode(MsgType.USER_UPDATE, { username, user: userToDict(user) }));
    }

    if (!isPause && pausedChanged) {
      const notReadyUsers = [...this.users.entries()].filter(([, u]) => !u.is_ready).map(([n]) => n);
      if (notReadyUsers.length === 0) {
        // everyone ready — continue
      } else if (notReadyUsers.length === 1 && notReadyUsers[0] === username) {
        user.is_ready = true;
        this.broadcast(encode(MsgType.USER_UPDATE, { username, user: userToDict(user) }));
        if ([...this.users.values()].every((u) => u.is_ready)) {
          this.broadcast(encode(MsgType.ALL_READY));
        }
      } else {
        this.broadcast(
          encode(MsgType.SYNC, { position: this.getCurrentPosition(), paused: true, set_by: 'System' }),
        );
        return;
      }
    }

    if (!isPause && ![...this.users.values()].every((u) => u.is_ready)) {
      this.broadcast(
        encode(MsgType.SYNC, { position: this.getCurrentPosition(), paused: true, set_by: 'System' }),
      );
      return;
    }

    if (!pausedChanged && !seeked) {
      this.position = newPosition;
      this.lastUpdateTime = nowSec();
      return;
    }

    this.position = newPosition;
    this.paused = isPause;
    this.lastUpdateTime = nowSec();
    this.setBy = username;

    this.broadcast(
      encode(MsgType.SYNC, { position: this.position, paused: this.paused, set_by: username }),
      username,
    );

    if (seeked) {
      this.broadcast(
        encode(MsgType.CHAT_BROADCAST, {
          username: 'System',
          message: `${username} seeked to ${Room._fmtTime(this.position)}`,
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

    this.paused = true;
    this.position = this.getCurrentPosition();
    this.lastUpdateTime = nowSec();
    this.setBy = 'System';
    this.broadcast(
      encode(MsgType.SYNC, { position: this.position, paused: true, set_by: 'System' }),
    );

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

  _handleReady(username, user, msg) {
    const wasReady = user.is_ready;
    user.is_ready = msg.is_ready !== undefined ? !!msg.is_ready : false;
    this.broadcast(encode(MsgType.USER_UPDATE, { username, user: userToDict(user) }));
    if (wasReady && !user.is_ready) {
      this.paused = true;
      this.position = this.getCurrentPosition();
      this.lastUpdateTime = nowSec();
      this.setBy = 'System';
      this.broadcast(
        encode(MsgType.SYNC, { position: this.position, paused: true, set_by: 'System' }),
      );
      this.broadcast(
        encode(MsgType.CHAT_BROADCAST, {
          username: 'System',
          message: `${username} is no longer ready — paused.`,
        }),
      );
    }
    if (this.users.size > 0 && [...this.users.values()].every((u) => u.is_ready)) {
      this.broadcast(encode(MsgType.ALL_READY));
    }
  }

  _handleKick(username, msg) {
    const isHost = username === this.hostUsername;
    const user = this.users.get(username);
    if (!isHost && (!user || !user.permissions.kick)) return;
    const target = toStr(msg.target, '');
    if (this.connections.has(target) && target !== this.hostUsername) {
      const reason = msg.reason !== undefined ? toStr(msg.reason, '') : `Kicked by ${username}`;
      const targetWs = this.connections.get(target);
      if (targetWs) {
        safeSend(targetWs, encode(MsgType.KICKED, { reason }));
        safeClose(targetWs);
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
    if (this.users.size > 0 && [...this.users.values()].every((u) => u.is_ready)) {
      this.broadcast(encode(MsgType.ALL_READY));
    }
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
    this.paused = true;
    this.position = this.getCurrentPosition();
    this.lastUpdateTime = nowSec();
    this.broadcast(
      encode(MsgType.SYNC, { position: this.position, paused: true, set_by: 'System' }),
    );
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

  // Ported from core/server.py (client has a "Ready All / Unready All" button).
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
    if ([...this.users.values()].every((u) => u.is_ready)) {
      this.broadcast(encode(MsgType.ALL_READY));
    }
  }

  _handleUnreadyAll(username) {
    if (username !== this.hostUsername) return;
    for (const [uname, u] of this.users) {
      if (uname !== this.hostUsername) {
        u.is_ready = false;
        this.broadcast(encode(MsgType.USER_UPDATE, { username: uname, user: userToDict(u) }));
      }
    }
    this.paused = true;
    this.position = this.getCurrentPosition();
    this.lastUpdateTime = nowSec();
    this.broadcast(
      encode(MsgType.SYNC, { position: this.position, paused: true, set_by: 'System' }),
    );
    this.broadcast(
      encode(MsgType.CHAT_BROADCAST, {
        username: 'System',
        message: 'Host marked all users as not ready.',
      }),
    );
  }

  async _handleCleanupRequest(username, msg) {
    if (username !== this.hostUsername) return;
    const ws = this.connections.get(username);

    if (!this.server) {
      if (ws) {
        safeSend(
          ws,
          encode(MsgType.CLEANUP_RESPONSE, {
            removed: 0,
            online: 0,
            error: 'Server has no GitHub token',
          }),
        );
      }
      return;
    }

    console.log(`[${this.roomName}] Host '${username}' requested server cleanup`);
    let result;
    try {
      result = await this.server.cleanupDeadServers();
    } catch (e) {
      result = { removed: 0, online: 0, error: String(e?.message || e) };
    }
    if (ws) {
      safeSend(ws, encode(MsgType.CLEANUP_RESPONSE, result));
    }
  }

  broadcast(message, exclude = null) {
    if (this.connections.size === 0) return;
    const targets = [];
    for (const [name, ws] of this.connections) {
      if (name !== exclude) targets.push([name, ws]);
    }
    if (targets.length === 0) return;

    const dead = [];
    for (const [name, ws] of targets) {
      try {
        ws.send(message);
      } catch (e) {
        console.warn(`[${this.roomName}] Broadcast send to '${name}' failed: ${e?.message || e}`);
        dead.push(name);
      }
    }
    for (const name of dead) {
      this.users.delete(name);
      this.connections.delete(name);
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
