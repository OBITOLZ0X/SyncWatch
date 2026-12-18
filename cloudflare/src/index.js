// Cloudflare Worker entry point — routes every WebSocket/HTTP request to the
// single Hub Durable Object that runs the SyncWatch multi-room server.
import { Hub } from './hub.js';

export { Hub };

const HUB_ID = 'global';

function getHubStub(env) {
  const id = env.HUB.idFromName(HUB_ID);
  // Optional region hint for new Durable Objects, e.g. wnam / enam / weur /
  // eeur / apac / me / afr / sam. Cloudflare still chooses the exact colo.
  const locationHint = String(env.HUB_LOCATION_HINT || '').trim();
  if (locationHint) {
    return env.HUB.get(id, { locationHint });
  }
  return env.HUB.get(id);
}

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
    return getHubStub(env).fetch(request);
  },
};
