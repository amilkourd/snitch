// Snitch on Cloudflare: every request (Vonage webhooks, Vonage's audio websocket, the phone app's
// /phone websocket, the /ui websocket) goes to one Durable Object, so they all share the live calls.

import {Env, SnitchHub} from './hub';

export {SnitchHub};

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    const hub = env.HUB.get(env.HUB.idFromName('snitch'));
    return hub.fetch(request);
  },
};
