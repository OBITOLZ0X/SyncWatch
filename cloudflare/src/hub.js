// Multi-room hub Durable Object — port of SyncWatchServer in "server host/server.py".
// A single Hub instance owns all rooms and their WebSocket connections.
import { DurableObject } from 'cloudflare:workers';
import { MsgType, encode, PROTOCOL_VERSION, SERVER_CAPABILITIES } from './protocol.js';
import { Room, toInt } from './room.js';

// The server-list location is configured by the deployer (your own GitHub repo).
// Required env/secrets: GITHUB_REPO (owner/repo) and GITHUB_TOKEN.
// Optional: GITHUB_PATH (default syncwatch_servers.json), GITHUB_BRANCH (default main).
const DEFAULT_GITHUB_PATH = 'syncwatch_servers.json';
const DEFAULT_GITHUB_BRANCH = 'main';
const SERVER_DATA_KEY_SEED = 'SyncWatch-Server-Data-2026';

const encoder = new TextEncoder();
const decoder = new TextDecoder();

function normalizeGithubRepo(value) {
  let text = String(value || '').trim();
  if (!text) return '';
  const lower = text.toLowerCase();
  for (const prefix of [
    'https://github.com/',
    'http://github.com/',
    'https://www.github.com/',
    'http://www.github.com/',
    'github.com/',
    'www.github.com/',
  ]) {
    if (lower.startsWith(prefix)) {
      text = text.slice(prefix.length);
      break;
    }
  }
  text = text.split('?')[0].split('#')[0].replace(/^\/+|\/+$/g, '');
  if (text.toLowerCase().endsWith('.git')) text = text.slice(0, -4);
  const parts = text.split('/').filter(Boolean);
  if (parts.length < 2) return '';
  return `${parts[0]}/${parts[1]}`;
}

function normalizeGithubPath(value) {
  const cleaned = String(value || '').trim().replace(/\\/g, '/').replace(/^\/+|\/+$/g, '');
  return cleaned || DEFAULT_GITHUB_PATH;
}

function normalizeGithubBranch(value) {
  return String(value || '').trim() || DEFAULT_GITHUB_BRANCH;
}

function encodeRepoPath(path) {
  return String(path).split('/').map(encodeURIComponent).join('/');
}

// ── Base64 / Base64URL helpers ──────────────────────────

function bytesToBinary(bytes) {
  let binary = '';
  for (let i = 0; i < bytes.length; i++) binary += String.fromCharCode(bytes[i]);
  return binary;
}

function binaryToBytes(binary) {
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
  return bytes;
}

function b64Encode(text) {
  return btoa(text);
}

function b64DecodeToUtf8(b64) {
  return decoder.decode(binaryToBytes(atob(b64)));
}

function b64urlEncodeBytes(bytes) {
  return btoa(bytesToBinary(bytes)).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

function b64urlDecodeToBytes(text) {
  let s = text.replace(/-/g, '+').replace(/_/g, '/');
  while (s.length % 4 !== 0) s += '=';
  return binaryToBytes(atob(s));
}

// ── AES-256-GCM helpers (compatible with AESGCM in core/token_utils.py) ──

let _keyPromise = null;

function getServerDataKey() {
  if (!_keyPromise) {
    _keyPromise = (async () => {
      const hash = await crypto.subtle.digest('SHA-256', encoder.encode(SERVER_DATA_KEY_SEED));
      return crypto.subtle.importKey('raw', hash, { name: 'AES-GCM' }, false, [
        'encrypt',
        'decrypt',
      ]);
    })();
  }
  return _keyPromise;
}

async function encryptServersData(rawJson) {
  try {
    const key = await getServerDataKey();
    const nonce = crypto.getRandomValues(new Uint8Array(12));
    const ciphertext = new Uint8Array(
      await crypto.subtle.encrypt({ name: 'AES-GCM', iv: nonce }, key, encoder.encode(rawJson)),
    );
    const raw = new Uint8Array(nonce.length + ciphertext.length);
    raw.set(nonce, 0);
    raw.set(ciphertext, nonce.length);
    return b64urlEncodeBytes(raw);
  } catch (e) {
    console.warn(`Encryption failed (${e?.message || e}), using plaintext`);
    return rawJson;
  }
}

async function decryptServersData(encrypted) {
  try {
    const key = await getServerDataKey();
    const raw = b64urlDecodeToBytes(encrypted);
    const nonce = raw.slice(0, 12);
    const ciphertext = raw.slice(12);
    const plaintext = await crypto.subtle.decrypt({ name: 'AES-GCM', iv: nonce }, key, ciphertext);
    return decoder.decode(plaintext);
  } catch {
    // Fallback: plain JSON (legacy / unencrypted)
    return encrypted;
  }
}

// ── WebSocket message reader ────────────────────────────

function makeReader(ws) {
  const queue = [];
  let pending = null;
  let closed = false;

  const toText = (data) => {
    if (typeof data === 'string') return data;
    if (data instanceof ArrayBuffer) return decoder.decode(new Uint8Array(data));
    if (ArrayBuffer.isView(data)) return decoder.decode(data);
    return String(data);
  };

  const onMessage = (event) => {
    const value = toText(event.data);
    if (pending) {
      const p = pending;
      pending = null;
      if (p.timer) clearTimeout(p.timer);
      p.resolve({ value });
    } else {
      queue.push(value);
    }
  };

  const onClose = () => {
    closed = true;
    if (pending) {
      const p = pending;
      pending = null;
      if (p.timer) clearTimeout(p.timer);
      p.resolve({ done: true });
    }
  };

  ws.addEventListener('message', onMessage);
  ws.addEventListener('close', onClose);
  ws.addEventListener('error', onClose);

  return {
    next(timeoutMs) {
      if (queue.length > 0) return Promise.resolve({ value: queue.shift() });
      if (closed) return Promise.resolve({ done: true });
      return new Promise((resolve) => {
        const p = { resolve, timer: null };
        if (timeoutMs) {
          p.timer = setTimeout(() => {
            if (pending === p) {
              pending = null;
              resolve({ timeout: true });
            }
          }, timeoutMs);
        }
        pending = p;
      });
    },
    dispose() {
      ws.removeEventListener('message', onMessage);
      ws.removeEventListener('close', onClose);
      ws.removeEventListener('error', onClose);
    },
  };
}

function safeSend(ws, message) {
  try {
    ws.send(message);
    return true;
  } catch {
    return false;
  }
}

// ── Hub Durable Object ──────────────────────────────────

export class Hub extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
    /** @type {Map<string, Room>} */
    this.rooms = new Map();
    this.started = false;
    this.publicUrl = '';
    this.country = 'Unknown';
    this.githubToken = String(env.GITHUB_TOKEN || '').trim();
    this.githubRepo = normalizeGithubRepo(env.GITHUB_REPO || '');
    this.githubPath = normalizeGithubPath(env.GITHUB_PATH || DEFAULT_GITHUB_PATH);
    this.githubBranch = normalizeGithubBranch(env.GITHUB_BRANCH || DEFAULT_GITHUB_BRANCH);
    this.githubConfigured = !!(this.githubToken && this.githubRepo);
    this.registrationNoticeShown = false;
    this.lastRegisteredAt = 0;
  }

  githubSetupInstructions() {
    return [
      'SyncWatch Worker server list is not configured - skipping registration.',
      'Configure YOUR OWN GitHub repo and token for this Worker:',
      '  GITHUB_REPO=your-username/your-repo',
      `  GITHUB_PATH=${this.githubPath}`,
      `  GITHUB_BRANCH=${this.githubBranch}`,
      '  GITHUB_TOKEN=<GitHub token with contents read/write>',
      'Also set GITHUB_REPO/GITHUB_PATH/GITHUB_BRANCH/GITHUB_TOKEN as Worker',
      'secrets/vars (wrangler secret put / wrangler.jsonc) and point the',
      'SyncWatch client Settings at the same repository/branch/path.',
      'Never publish to someone else\'s server list. See cloudflare/README.md.',
    ].join('\n');
  }

  githubApiUrl() {
    if (!this.githubRepo) return '';
    return `https://api.github.com/repos/${this.githubRepo}/contents/${encodeRepoPath(this.githubPath)}`;
  }

  githubGetUrl() {
    const api = this.githubApiUrl();
    return api ? `${api}?ref=${encodeURIComponent(this.githubBranch)}` : '';
  }

  triggerRegister() {
    if (!this.githubConfigured) {
      if (!this.registrationNoticeShown) {
        this.registrationNoticeShown = true;
        console.warn(this.githubSetupInstructions());
      }
      this.lastRegisteredAt = Date.now();
      return;
    }
    const register = this.registerOnGithub().catch((e) =>
      console.error('Register failed:', e?.message || e),
    );
    if (typeof this.ctx.waitUntil === 'function') this.ctx.waitUntil(register);
  }

  async fetch(request) {
    if (!this.started) {
      this.started = true;
      const url = new URL(request.url);
      this.publicUrl = `${url.protocol === 'https:' ? 'wss' : 'ws'}://${url.host}`;
      this.triggerRegister();
    } else if (this.githubConfigured && Date.now() - this.lastRegisteredAt > 30 * 60 * 1000) {
      // Keep the GitHub entry's last_seen fresh without re-registering on every connection
      this.triggerRegister();
    }

    const upgrade = (request.headers.get('Upgrade') || '').toLowerCase();
    if (upgrade !== 'websocket') {
      return new Response(
        JSON.stringify({
          name: 'SyncWatch Server',
          status: 'online',
          rooms: this.rooms.size,
        }),
        { status: 200, headers: { 'content-type': 'application/json' } },
      );
    }

    const [client, server] = Object.values(new WebSocketPair());
    server.accept();
    this.handleSocket(server).catch((e) => {
      console.error('Socket handler error:', e?.stack || e?.message || e);
      try {
        server.close(1011, 'internal error');
      } catch {
        // ignore
      }
    });
    return new Response(null, { status: 101, webSocket: client });
  }

  async handleSocket(ws) {
    const reader = makeReader(ws);
    let room = null;
    let roomName = null;

    try {
      const first = await reader.next(15000);
      if (first.timeout) {
        console.warn('Connection timed out waiting for join');
        return;
      }
      if (first.done) return;

      let msg;
      try {
        msg = JSON.parse(first.value);
      } catch {
        msg = null;
      }
      if (!msg || typeof msg !== 'object' || Array.isArray(msg)) {
        safeSend(ws, encode(MsgType.ERROR, { message: 'Expected join message' }));
        return;
      }

      // ROOM_COUNT_REQUEST — simple query, no room needed
      if (msg.type === MsgType.ROOM_COUNT_REQUEST) {
        safeSend(
          ws,
          JSON.stringify({
            type: MsgType.ROOM_COUNT_RESPONSE,
            room_count: this.rooms.size,
            rooms: [...this.rooms.values()].map((r) => ({
              name: r.roomName,
              users: r.users.size,
              max_users: r.maxUsers,
            })),
            server_ts: Date.now(),
            client_ts: msg.client_ts ?? null,
            proto: PROTOCOL_VERSION,
            caps: SERVER_CAPABILITIES,
          }),
        );
        try {
          ws.close();
        } catch {
          // ignore
        }
        return;
      }

      if (msg.type !== MsgType.JOIN) {
        safeSend(ws, encode(MsgType.ERROR, { message: 'Expected join message' }));
        return;
      }

      const username = String(msg.username ?? '').trim();
      const password = String(msg.password ?? '');
      roomName = String(msg.room ?? '').trim();

      if (!roomName) {
        safeSend(ws, encode(MsgType.ERROR, { message: 'Room name is required' }));
        return;
      }

      // Check if this is the host creating the room or a joiner
      let isHost = !!msg.is_host;

      if (this.rooms.has(roomName)) {
        room = this.rooms.get(roomName);
        // Room exists — if this user claims to be host, reject (room already has a host)
        if (isHost) {
          safeSend(
            ws,
            encode(MsgType.ERROR, {
              message: `Room '${roomName}' already exists. Use Join with the room token instead.`,
            }),
          );
          return;
        }
      } else {
        // Room doesn't exist — only host can create it
        if (!isHost) {
          safeSend(
            ws,
            encode(MsgType.ERROR, {
              message: `Room '${roomName}' not found. Make sure the host has created it.`,
            }),
          );
          return;
        }
        room = new Room({
          roomName,
          password,
          maxUsers: toInt(msg.max_users, 10),
          hostUsername: username,
          shareInfo: msg.share_info !== undefined ? !!msg.share_info : true,
          featuresEnabled: msg.features_enabled !== undefined ? !!msg.features_enabled : false,
          roomToken: msg.room_token !== undefined ? String(msg.room_token) : '',
          server: this,
        });
        this.rooms.set(roomName, room);
        isHost = true;
        console.log(`[${roomName}] Room created by '${username}'`);
      }

      const clientInfo = {
        caps: Array.isArray(msg.caps) ? msg.caps.filter((c) => typeof c === 'string') : [],
        rtt_ms: msg.rtt_ms ?? 0,
        client_ts: msg.client_ts,
        proto: msg.proto ?? 1,
      };
      await room.handleConnection(ws, reader, username, password, isHost, clientInfo);
    } catch (e) {
      console.warn('Global handler error:', e?.message || e);
    } finally {
      reader.dispose();
      if (roomName && this.rooms.has(roomName) && this.rooms.get(roomName).users.size === 0) {
        this.rooms.delete(roomName);
        console.log(`[${roomName}] Room deleted (empty)`);
      }
      try {
        ws.close();
      } catch {
        // ignore
      }
    }
  }

  // ── GitHub discovery / cleanup ──────────────────────────

  githubHeaders() {
    return {
      Authorization: `token ${this.githubToken}`,
      'User-Agent': 'SyncWatchServer/1.0',
      Accept: 'application/vnd.github.v3+json',
    };
  }

  async getCountry() {
    try {
      const resp = await fetch('http://ip-api.com/json/?fields=country', {
        headers: { 'User-Agent': 'SyncWatchServer/1.0' },
        signal: AbortSignal.timeout(10000),
      });
      if (resp.ok) {
        const data = await resp.json();
        const country = data?.country || '';
        if (country) return country;
      }
    } catch {
      // fall through
    }
    console.warn('Failed to get country from geolocation API');
    return 'Unknown';
  }

  async resolveHostIps(hostname) {
    const lookup = async (type) => {
      try {
        const resp = await fetch(
          `https://cloudflare-dns.com/dns-query?name=${encodeURIComponent(hostname)}&type=${type}`,
          {
            headers: { accept: 'application/dns-json' },
            signal: AbortSignal.timeout(10000),
          },
        );
        if (!resp.ok) return '';
        const data = await resp.json();
        const wanted = type === 'A' ? 1 : 28;
        const answer = (Array.isArray(data?.Answer) ? data.Answer : []).find(
          (item) => item?.type === wanted && typeof item?.data === 'string',
        );
        return answer?.data || '';
      } catch {
        return '';
      }
    };
    const [ipv4, ipv6] = await Promise.all([lookup('A'), lookup('AAAA')]);
    return { ipv4, ipv6 };
  }

  async registerOnGithub(retries = 3) {
    try {
      await this._registerOnGithub(retries);
    } finally {
      this.lastRegisteredAt = Date.now();
    }
  }

  async _registerOnGithub(retries = 3) {
    if (!this.githubConfigured) {
      console.log('No GitHub server-list repository/token configured — skipping server registration');
      return;
    }
    if (!this.publicUrl) return;

    this.country = await this.getCountry();
    const isSecure = this.publicUrl.startsWith('wss://');
    const port = isSecure ? 443 : 80;
    const hostname = this.publicUrl.replace(/^wss?:\/\//, '').replace(/:\d+$/, '');
    const { ipv4, ipv6 } = await this.resolveHostIps(hostname);

    const serverEntry = {
      url: this.publicUrl,
      country: this.country,
      port,
      host: ipv4 || ipv6 || hostname,
      ipv4,
      ipv6,
      status: 'online',
      last_seen: new Date().toISOString().replace(/\.\d{3}Z$/, 'Z'),
    };

    console.log(
      `Registering server: ${this.publicUrl} [${this.country}] ipv4=${ipv4 || '-'} ipv6=${ipv6 || '-'}`,
    );
    const headers = this.githubHeaders();

    for (let attempt = 0; attempt < retries; attempt++) {
      let servers = [];
      let sha = '';

      try {
        const resp = await fetch(this.githubGetUrl(), {
          headers,
          signal: AbortSignal.timeout(15000),
        });
        if (resp.status === 401) {
          console.error(
            "GitHub authentication failed (HTTP 401). Your GITHUB_TOKEN may be expired or lacks 'repo' scope. Server will run without registration.",
          );
          return;
        }
        if (resp.status === 404) {
          console.log(`${this.githubPath} does not exist yet — will create it`);
        } else if (!resp.ok) {
          console.warn(`Failed to fetch servers file (HTTP ${resp.status}): ${await resp.text()}`);
          continue;
        } else {
          const data = await resp.json();
          sha = data.sha || '';
          const contentB64 = String(data.content || '').replace(/\n/g, '');
          if (contentB64) {
            try {
              const rawDecoded = b64DecodeToUtf8(contentB64);
              if (rawDecoded.trim()) {
                // Data on GitHub is encrypted — decrypt first
                try {
                  const decrypted = await decryptServersData(rawDecoded);
                  servers = JSON.parse(decrypted);
                } catch {
                  // Fallback: plain JSON (legacy entries)
                  servers = JSON.parse(rawDecoded);
                }
              }
            } catch (e) {
              console.warn(
                `Could not parse existing servers JSON (${e?.message || e}), starting fresh`,
              );
              servers = [];
            }
          }
        }
      } catch (e) {
        console.warn(`Failed to fetch servers file: ${e?.message || e}`);
        continue;
      }

      if (!Array.isArray(servers)) servers = [];
      // Remove old entry for this server (by URL), then add new one
      servers = servers.filter((s) => s && s.url !== this.publicUrl);
      servers.push(serverEntry);
      servers = servers.slice(-50);

      // Encrypt and encode
      const newContentJson = JSON.stringify(servers, null, 2);
      const encrypted = await encryptServersData(newContentJson);
      const newContentB64 = b64Encode(encrypted);

      const payload = {
        message: `Register server: ${this.publicUrl}`,
        content: newContentB64,
        branch: this.githubBranch,
      };
      if (sha) payload.sha = sha;

      try {
        const resp = await fetch(this.githubApiUrl(), {
          method: 'PUT',
          headers: { ...headers, 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
          signal: AbortSignal.timeout(15000),
        });
        if (resp.status === 409) {
          console.log(`SHA conflict (attempt ${attempt + 1}/${retries}) — retrying...`);
          continue;
        }
        if (!resp.ok) {
          console.error(
            `Failed to register server (HTTP ${resp.status}): ${await resp.text()}`,
          );
          return;
        }
        const result = await resp.json();
        const newSha = result?.content?.sha || '';
        console.log(`Server registered on GitHub successfully: ${newSha.slice(0, 8)}`);
        return;
      } catch (e) {
        console.error(`Failed to register server: ${e?.message || e}`);
        return;
      }
    }

    console.warn(`Failed to register server after ${retries} attempts`);
  }

  async cleanupDeadServers() {
    if (!this.githubConfigured) {
      return {
        removed: 0,
        online: 0,
        error: 'Server list is not configured (set GITHUB_REPO and GITHUB_TOKEN for this Worker)',
      };
    }

    console.log('Cleanup: fetching servers list from GitHub…');
    const headers = this.githubHeaders();

    let sha = '';
    let servers = [];
    try {
      const resp = await fetch(this.githubGetUrl(), {
        headers,
        signal: AbortSignal.timeout(15000),
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      sha = data.sha || '';
      const raw = b64DecodeToUtf8(String(data.content || '').replace(/\n/g, '')).trim();
      try {
        const decrypted = await decryptServersData(raw);
        servers = JSON.parse(decrypted);
      } catch {
        servers = JSON.parse(raw);
      }
    } catch (e) {
      console.error(`Cleanup: failed to fetch servers: ${e?.message || e}`);
      return { removed: 0, online: 0, error: String(e?.message || e) };
    }

    if (!Array.isArray(servers) || servers.length === 0) {
      return { removed: 0, online: 0, error: 'No servers found' };
    }

    // Probe every server with a WebSocket handshake (Workers have no raw TCP ping)
    const checked = await Promise.all(
      servers.map(async (srv) => {
        const url = String(srv?.url || '');
        const online = await checkServerOnline(url);
        return { ...srv, status: online ? 'online' : 'offline' };
      }),
    );

    const online = checked.filter((s) => s.status === 'online');
    const offline = checked.filter((s) => s.status !== 'online');

    if (offline.length === 0) {
      console.log(`Cleanup: all ${online.length} servers are online`);
      return { removed: 0, online: online.length, error: '' };
    }

    console.log(
      `Cleanup: ${online.length} online, ${offline.length} offline — removing offline servers`,
    );

    try {
      const newContent = JSON.stringify(online, null, 2);
      const encrypted = await encryptServersData(newContent);
      const payload = {
        message: `Cleanup: removed ${offline.length} dead servers, ${online.length} remain`,
        content: b64Encode(encrypted),
        sha,
        branch: this.githubBranch,
      };
      const resp = await fetch(this.githubApiUrl(), {
        method: 'PUT',
        headers: { ...headers, 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
        signal: AbortSignal.timeout(15000),
      });
      if (!resp.ok) {
        throw new Error(`HTTP ${resp.status}: ${await resp.text()}`);
      }
      const result = await resp.json();
      console.log(
        `Cleanup: GitHub update successful, SHA=${(result?.content?.sha || '').slice(0, 8)}`,
      );
      return { removed: offline.length, online: online.length, error: '' };
    } catch (e) {
      console.error(`Cleanup: failed to update GitHub: ${e?.message || e}`);
      return { removed: 0, online: online.length, error: String(e?.message || e) };
    }
  }
}

async function checkServerOnline(url) {
  if (!url) return false;
  try {
    const httpUrl = url.replace(/^ws(s?):\/\//i, 'http$1://');
    const resp = await fetch(httpUrl, {
      headers: { Upgrade: 'websocket' },
      signal: AbortSignal.timeout(5000),
    });
    if (resp.status !== 101 || !resp.webSocket) return false;
    const ws = resp.webSocket;
    ws.accept();
    try {
      ws.close();
    } catch {
      // ignore
    }
    return true;
  } catch {
    return false;
  }
}
