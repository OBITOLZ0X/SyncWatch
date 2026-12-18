// Cloudflare Worker entry point — routes every WebSocket/HTTP request to the
// single Hub Durable Object that runs the SyncWatch multi-room server.
import { Hub } from './hub.js';

export { Hub };

export default {
  async fetch(request, env) {
    const url = new URL(request.url);

    if (url.pathname === '/healthz') {
      return new Response('ok', {
        status: 200,
        headers: { 'content-type': 'text/plain; charset=utf-8' },
      });
    }

    // The request URL keeps the public host (wss://<worker>.workers.dev), so the
    // Hub can register itself on GitHub without any extra hints.
    return env.HUB.get(env.HUB.idFromName('global')).fetch(request);
  },
};
