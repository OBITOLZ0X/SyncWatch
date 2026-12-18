// SyncWatch protocol constants — mirrors core/protocol.py and server/server.py
export const PROTOCOL_VERSION = 2;
export const SERVER_CAPABILITIES = Object.freeze(['clock', 'sched', 'batch']);
export const CLIENT_CAPABILITIES = Object.freeze(['clock', 'sched', 'batch']);

export const MsgType = Object.freeze({
  JOIN: 'join',
  STATE_UPDATE: 'state_update',
  CHAT: 'chat',
  FILE_INFO: 'file_info',
  READY: 'ready',
  KICK: 'kick',
  SET_PERMISSION: 'set_permission',
  MAKE_READY: 'make_ready',
  MAKE_NOT_READY: 'make_not_ready',
  MUTE_CHAT: 'mute_chat',
  MUTE_USER: 'mute_user',
  READY_ALL: 'ready_all',
  UNREADY_ALL: 'unready_all',

  WELCOME: 'welcome',
  USER_JOINED: 'user_joined',
  USER_LEFT: 'user_left',
  SYNC: 'sync',
  CHAT_BROADCAST: 'chat_broadcast',
  USER_UPDATE: 'user_update',
  KICKED: 'kicked',
  PERMISSION_UPDATE: 'permission_update',
  CHAT_MUTED: 'chat_muted',
  ERROR: 'error',
  ALL_READY: 'all_ready',
  PONG: 'pong',
  BATCH: 'batch',

  CLEANUP_REQUEST: 'cleanup_request',
  CLEANUP_RESPONSE: 'cleanup_response',

  ROOM_COUNT_REQUEST: 'room_count_request',
  ROOM_COUNT_RESPONSE: 'room_count_response',
});

export function encode(type, fields = {}) {
  return JSON.stringify({ type, ...fields });
}

export function decode(data) {
  return JSON.parse(data);
}
