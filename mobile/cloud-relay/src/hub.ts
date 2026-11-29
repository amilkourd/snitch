// The Snitch call hub on Cloudflare: one Durable Object holds the live calls, the phone app's
// /phone socket, Vonage's /audio sockets and the /ui sockets. It is the laptop server's phone mode
// (server/calls.py with ANALYSIS_MODE=phone), ported: the phone app does the speech-to-text and the
// tagging, this hub runs the risk formula and the Vonage actions.
//
// Privacy: call audio is forwarded frame by frame and never stored; turn text from the app is kept
// in memory for the current call only (relative names for the OTP) and goes to /ui, never to logs.

import {
  OtpSession,
  OTP_TIMEOUT_MS,
  WarningLedger,
  findRelativeInWords,
  newCode,
  normalizeStt,
  smsText,
  warningText,
  wordsOf,
} from './actions';
import {LEVEL_ORDER, RiskState, RiskTracker, TACTICS, asScores, toUi} from './risk';
import {Vonage, VonageError, callerNcco, conversationName, omaNcco, verifySignedWebhook, websocketNcco} from './vonage';

export interface Env {
  HUB: DurableObjectNamespace;
  PHONE_TOKEN?: string;
  UI_TOKEN?: string;
  ENABLE_SIM?: string;
  VONAGE_APPLICATION_ID?: string;
  VONAGE_PRIVATE_KEY?: string;
  VONAGE_NUMBER?: string;
  OMA_NUMBER?: string;
  RELATIVES?: string;
  VONAGE_SIGNATURE_SECRET?: string; // verify Vonage's signed webhooks (preferred)
  VONAGE_API_KEY?: string; // when set, the webhook JWT's api_key must match
  WEBHOOK_KEY?: string; // fallback: a secret ?key= in the answer and event URLs
  VONAGE_API_BASE?: string;
  SMS_FROM?: string;
  WARNING_LANGUAGE?: string;
  WARNING_STYLE?: string;
}

const SAMPLE_RATE = 16000;
const ENDED_STATUSES = new Set(['completed', 'failed', 'rejected', 'busy', 'timeout', 'cancelled', 'unanswered']);
const CLAIMS_RELATIVE_MIN_P = 0.5;
const PHONE_EVENTS = new Set(['action', 'risk', 'analyser']);
const AUTH_TIMEOUT_MS = 5000;
const SIM_PHONE_GRACE_MS = 3000;
const MAX_TEXT = 2000;
const PHONE_SILENCE_MS = 30000; // the app pings every 10 s; silence this long means it is gone
const NO_PHONE = 'Not protected: no phone app connected';
const PHONE_LOST = 'Not protected: phone disconnected';

type Call = {
  callId: string;
  sim: boolean;
  from: string;
  to: string;
  callerUuid: string | null;
  omaUuid: string | null;
  wsUuid: string | null;
  convName: string;
  audioToken: string;
  tracker: RiskTracker;
  ledger: WarningLedger;
  otp: OtpSession | null;
  otpStarted: boolean;
  otpTimer: ReturnType<typeof setTimeout> | null;
  words: Set<string>;
  turnIdx: number;
  ended: boolean;
  wsRequested: boolean;
  audio: WebSocket | null;
  phoneStarted: boolean;
  unprotected: boolean;
  maxLevel: string;
};

function token(n = 24): string {
  const a = new Uint8Array(n);
  crypto.getRandomValues(a);
  return btoa(String.fromCharCode(...a)).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

function safeEqual(a: string, b: string): boolean {
  if (!a || !b || a.length !== b.length) {
    return false;
  }
  let diff = 0;
  for (let i = 0; i < a.length; i++) {
    diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  }
  return diff === 0;
}

function parseRelatives(raw: string | undefined): Record<string, string> {
  if (!raw) {
    return {};
  }
  try {
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      return {};
    }
    return Object.fromEntries(Object.entries(parsed).filter(([, v]) => !String(v).includes('...')).map(([k, v]) => [k, String(v)]));
  } catch {
    return {};
  }
}

function isBinary(x: unknown): boolean {
  return typeof x === 'object' && x !== null && typeof (x as ArrayBuffer).byteLength === 'number' && !('type' in (x as object));
}

/** Binary frames as ArrayBuffers (newer compatibility dates deliver Blobs unless asked). */
function arrayBuffers(ws: WebSocket) {
  try {
    (ws as unknown as {binaryType: string}).binaryType = 'arraybuffer';
  } catch {
    // older runtimes deliver ArrayBuffers already
  }
}

/** A websocket frame as an ArrayBuffer, or null for text frames. */
function asBinary(data: unknown): ArrayBuffer | null {
  if (typeof data === 'string' || data === null || data === undefined) {
    return null;
  }
  if (ArrayBuffer.isView(data)) {
    const v = data as ArrayBufferView;
    return v.buffer.slice(v.byteOffset, v.byteOffset + v.byteLength) as ArrayBuffer;
  }
  return isBinary(data) ? (data as ArrayBuffer) : null;
}

const json = (data: unknown, status = 200) =>
  new Response(JSON.stringify(data), {status, headers: {'content-type': 'application/json'}});

export class SnitchHub {
  private calls = new Map<string, Call>();
  private legs = new Map<string, string>(); // leg uuid -> call id
  private phone: WebSocket | null = null;
  private uis = new Set<WebSocket>();
  private vonage: Vonage;
  private relatives: Record<string, string>;
  private base = ''; // https://<this worker>, from the first request

  constructor(private state: DurableObjectState, private env: Env) {
    this.vonage = new Vonage({
      applicationId: env.VONAGE_APPLICATION_ID ?? '',
      privateKeyPem: (env.VONAGE_PRIVATE_KEY ?? '').replace(/\\n/g, '\n'),
      number: env.VONAGE_NUMBER ?? '',
      apiBase: (env.VONAGE_API_BASE || 'https://api.nexmo.com').replace(/\/+$/, ''),
      smsFrom: env.SMS_FROM ?? '',
      warningLanguage: env.WARNING_LANGUAGE || 'en-GB',
      warningStyle: Number(env.WARNING_STYLE || 0),
    });
    this.relatives = parseRelatives(env.RELATIVES);
  }

  // ---- routing ----------------------------------------------------------------------------------

  async fetch(request: Request): Promise<Response> {
    const url = new URL(request.url);
    if (!this.base) {
      this.base = `https://${url.host}`;
    }
    const upgrade = request.headers.get('Upgrade')?.toLowerCase() === 'websocket';
    try {
      switch (url.pathname) {
        case '/':
        case '/health':
          return json({ok: true});
        case '/status':
          if (!this.uiAuthorized(request)) {
            return json({error: 'unauthorized'}, 401);
          }
          return json({
            phone_connected: this.phone !== null,
            calls: [...this.calls.values()].filter(c => !c.ended).length,
            vonage_configured: this.vonage.configured,
            oma_number_set: Boolean(this.env.OMA_NUMBER),
            relatives: Object.keys(this.relatives).length,
            sim: this.env.ENABLE_SIM === '1',
            webhook_auth: this.env.VONAGE_SIGNATURE_SECRET ? 'signed' : this.env.WEBHOOK_KEY ? 'key' : 'none (webhooks refused)',
            set: Object.keys(this.env).filter(k => k !== 'HUB' && Boolean((this.env as unknown as Record<string, unknown>)[k])).sort(), // names only
          });
        case '/answer':
          return await this.answer(request, url);
        case '/event':
          return await this.event(request, url);
        case '/audio':
          return upgrade ? this.audioSocket(url) : json({error: 'websocket only'}, 426);
        case '/phone':
          return upgrade ? this.phoneSocket(request, url) : json({error: 'websocket only'}, 426);
        case '/ui':
          return upgrade ? this.uiSocket() : json({error: 'websocket only'}, 426);
      }
      const hang = url.pathname.match(/^\/calls\/([^/]+)\/hangup$/);
      if (hang && request.method === 'POST') {
        if (!this.uiAuthorized(request)) {
          return json({error: 'unauthorized'}, 401);
        }
        const call = this.calls.get(decodeURIComponent(hang[1]));
        if (!call) {
          return json({error: 'no such call'}, 404);
        }
        await this.hangup(call);
        return json({ok: true, call_id: call.callId});
      }
      if (url.pathname.startsWith('/sim/') && this.env.ENABLE_SIM === '1') {
        if (!this.uiAuthorized(request)) {
          return json({error: 'unauthorized'}, 401);
        }
        return await this.sim(request, url);
      }
      return json({error: 'not found'}, 404);
    } catch (e) {
      console.error('request failed', url.pathname, (e as Error).name);
      return json({error: 'server error'}, 500);
    }
  }

  private uiAuthorized(request: Request): boolean {
    const expected = this.env.UI_TOKEN ?? '';
    const auth = request.headers.get('Authorization') ?? '';
    return Boolean(expected) && auth.startsWith('Bearer ') && safeEqual(auth.slice(7).trim(), expected);
  }

  /**
   * Vonage's answer and event webhooks fail closed: every configured check must pass (the signed
   * JWT when VONAGE_SIGNATURE_SECRET is set, the ?key= when WEBHOOK_KEY is set), and with neither
   * configured every webhook is refused, so nobody else can start a call (which rings Oma).
   */
  private async webhookOk(request: Request, url: URL, body: string): Promise<boolean> {
    const secret = this.env.VONAGE_SIGNATURE_SECRET ?? '';
    const key = this.env.WEBHOOK_KEY ?? '';
    if (!secret && !key) {
      console.warn('webhook refused', url.pathname, 'no VONAGE_SIGNATURE_SECRET or WEBHOOK_KEY set');
      return false;
    }
    if (secret) {
      const why = await verifySignedWebhook(
        request.headers.get('Authorization'),
        {secret, applicationId: this.env.VONAGE_APPLICATION_ID, apiKey: this.env.VONAGE_API_KEY},
        request.method === 'POST' ? body : '',
        m => console.warn('webhook', url.pathname, m),
      );
      if (why) {
        console.warn('webhook refused', url.pathname, why);
        return false;
      }
    }
    if (key && !safeEqual(url.searchParams.get('key') ?? '', key)) {
      console.warn('webhook refused', url.pathname, 'wrong or missing key');
      return false;
    }
    return true;
  }

  /** Event URL for the legs this hub creates (carries the WEBHOOK_KEY when that is the check). */
  private eventUrl(): string {
    const key = this.env.WEBHOOK_KEY;
    return `${this.base}/event${key ? `?key=${encodeURIComponent(key)}` : ''}`;
  }

  // ---- UI and phone fan-out -------------------------------------------------------------------

  private broadcast(event: Record<string, unknown>) {
    const msg = JSON.stringify(event);
    for (const ws of [...this.uis]) {
      try {
        ws.send(msg);
      } catch {
        this.uis.delete(ws);
      }
    }
  }

  private phoneSend(call: Call | null, event: Record<string, unknown> | ArrayBuffer): boolean {
    if (!this.phone || (call && !call.phoneStarted)) {
      return false;
    }
    try {
      this.phone.send(isBinary(event) ? (event as ArrayBuffer) : JSON.stringify(event));
      return true;
    } catch {
      return false;
    }
  }

  private emit(call: Call, event: Record<string, unknown>) {
    event.call_id ??= call.callId;
    event.ts ??= Math.round(Date.now()) / 1000;
    if (PHONE_EVENTS.has(String(event.type))) {
      this.phoneSend(call, event);
    }
    this.broadcast(event);
  }

  private emitStatus(call: Call, status: string, detail = '') {
    const ev: Record<string, unknown> = {type: 'call', status, sim: call.sim, from: call.from};
    if (detail) {
      ev.detail = detail;
    }
    this.emit(call, ev);
  }

  private emitAction(call: Call, action: string, detail: string, extra: Record<string, unknown> = {}) {
    this.emit(call, {type: 'action', action, detail, ...extra});
  }

  private emitRisk(call: Call, state: RiskState) {
    this.trackMax(call, state);
    this.emit(call, {type: 'risk', risk: toUi(state)});
  }

  private trackMax(call: Call, state: RiskState) {
    if (LEVEL_ORDER[state.level] > LEVEL_ORDER[call.maxLevel]) {
      call.maxLevel = state.level;
    }
  }

  // ---- call lifecycle -------------------------------------------------------------------------

  private newCall(callId: string, init: Partial<Call>): Call {
    const call: Call = {
      callId,
      sim: false,
      from: '',
      to: '',
      callerUuid: null,
      omaUuid: null,
      wsUuid: null,
      convName: '',
      audioToken: token(),
      tracker: new RiskTracker(),
      ledger: new WarningLedger(),
      otp: null,
      otpStarted: false,
      otpTimer: null,
      words: new Set(),
      turnIdx: 0,
      ended: false,
      wsRequested: false,
      audio: null,
      phoneStarted: false,
      unprotected: false,
      maxLevel: 'green',
      ...init,
    };
    this.calls.set(callId, call);
    return call;
  }

  private async answer(request: Request, url: URL): Promise<Response> {
    const body = request.method === 'POST' ? await request.text() : '';
    if (!(await this.webhookOk(request, url, body))) {
      return json({error: 'unauthorized'}, 401);
    }
    const params: Record<string, unknown> = Object.fromEntries(url.searchParams);
    delete params.key;
    if (body) {
      try {
        Object.assign(params, JSON.parse(body));
      } catch {
        // query parameters only
      }
    }
    const callerUuid = String(params.uuid ?? '');
    if (!callerUuid) {
      return json({error: 'missing uuid'}, 400);
    }
    let call = this.calls.get(callerUuid);
    if (!call) {
      call = this.newCall(callerUuid, {
        callerUuid,
        from: String(params.from ?? ''),
        to: String(params.to ?? ''),
        convName: conversationName(callerUuid),
      });
      this.legs.set(callerUuid, callerUuid);
      console.log('inbound call', call.callId);
      this.emitStatus(call, 'ringing');
      if (!this.phone) {
        this.emit(call, {type: 'analyser', analyser: 'phone', reason: NO_PHONE});
      }
      this.state.waitUntil(this.bridge(call));
    }
    return json(callerNcco(call.convName));
  }

  private async bridge(call: Call) {
    if (!this.env.OMA_NUMBER) {
      this.emitStatus(call, 'error', 'OMA_NUMBER is not set');
      return;
    }
    try {
      call.omaUuid = await this.vonage.createPhoneLeg(this.env.OMA_NUMBER, omaNcco(call.convName), this.eventUrl());
      this.legs.set(call.omaUuid, call.callId);
      this.emitStatus(call, 'dialing_oma');
    } catch (e) {
      console.error('could not ring Oma', call.callId, (e as Error).message);
      this.emitStatus(call, 'error', `could not ring Oma: ${(e as Error).message}`);
    }
  }

  private async connectAudioLeg(call: Call) {
    if (call.wsRequested || !call.callerUuid || !call.omaUuid) {
      return;
    }
    call.wsRequested = true;
    const uri = `${this.base.replace(/^https:/, 'wss:')}/audio?call=${encodeURIComponent(call.callId)}&token=${call.audioToken}`;
    try {
      call.wsUuid = await this.vonage.createWebsocketLeg(
        uri,
        call.callId,
        websocketNcco(call.convName, call.callerUuid, call.omaUuid),
        this.eventUrl(),
      );
      this.legs.set(call.wsUuid, call.callId);
    } catch (e) {
      console.error('no audio leg', call.callId, (e as Error).message);
      this.emitStatus(call, 'error', `no audio stream: ${(e as Error).message}`);
    }
  }

  private async event(request: Request, url: URL): Promise<Response> {
    const body = await request.text();
    if (!(await this.webhookOk(request, url, body))) {
      return json({error: 'unauthorized'}, 401);
    }
    let payload: Record<string, unknown> = {};
    try {
      payload = JSON.parse(body) as Record<string, unknown>;
    } catch {
      // empty body
    }
    try {
      await this.onEvent(payload);
    } catch (e) {
      console.error('event handling failed', (e as Error).name); // always 200, or Vonage retries
    }
    return json({ok: true});
  }

  private async onEvent(payload: Record<string, unknown>) {
    const leg = String(payload.uuid ?? '');
    const status = String(payload.status ?? '');
    const callId = this.legs.get(leg);
    console.log('event', leg, status, callId ?? '-');
    const call = callId ? this.calls.get(callId) : undefined;
    if (!call) {
      return;
    }
    if (leg === call.omaUuid && status === 'answered') {
      this.emitStatus(call, 'connected');
      this.state.waitUntil(this.connectAudioLeg(call));
    } else if (leg === call.omaUuid && status === 'ringing') {
      this.emitStatus(call, 'ringing_oma');
    } else if (ENDED_STATUSES.has(status) && (leg === call.callerUuid || leg === call.omaUuid)) {
      const who = leg === call.callerUuid ? 'caller' : 'Oma';
      await this.hangupLegs(call, leg);
      this.endCall(call, status === 'completed' ? `${who} hung up` : `${who} leg ${status}`);
    } else if (ENDED_STATUSES.has(status) && leg === call.wsUuid && !call.ended) {
      this.emitStatus(call, 'audio_lost');
    }
  }

  private async hangupLegs(call: Call, exclude: string | null = null): Promise<string[]> {
    const errors: string[] = [];
    for (const leg of [call.callerUuid, call.omaUuid, call.wsUuid]) {
      if (!leg || leg === exclude) {
        continue;
      }
      try {
        await this.vonage.hangup(leg);
      } catch (e) {
        errors.push((e as Error).message);
      }
    }
    return errors;
  }

  /** Oma pressed the big button. Never called automatically. */
  private async hangup(call: Call) {
    const errors = call.sim ? [] : await this.hangupLegs(call);
    this.emitAction(call, 'hung_up', 'Oma pressed hang up' + (errors.length ? ` (${errors.join('; ')})` : ''));
    this.endCall(call, 'Oma hung up');
  }

  private endCall(call: Call, reason: string) {
    if (call.ended) {
      return;
    }
    call.ended = true;
    if (call.otpTimer) {
      clearTimeout(call.otpTimer);
    }
    this.phoneSend(call, {type: 'call_end', call_id: call.callId, reason, ts: Date.now() / 1000});
    this.emitStatus(call, 'ended', reason);
    this.calls.delete(call.callId);
    for (const leg of [call.callerUuid, call.omaUuid, call.wsUuid]) {
      if (leg) {
        this.legs.delete(leg);
      }
    }
    call.words.clear();
    try {
      call.audio?.close(1000, 'call ended');
    } catch {
      // already closed
    }
    console.log('call ended', call.callId, reason, 'max', call.maxLevel);
  }

  /** The phone app analyses every call (ANALYSIS_MODE=phone: there is no laptop to fall back on). */
  private startAnalysis(call: Call) {
    if (call.phoneStarted) {
      return;
    }
    if (!this.phone) {
      this.markUnprotected(call, NO_PHONE);
      return;
    }
    call.phoneStarted = true;
    const ts = Date.now() / 1000;
    this.phoneSend(call, {type: 'call_start', call_id: call.callId, analyser: 'phone', sim: call.sim, sample_rate: SAMPLE_RATE, ts});
    if (call.turnIdx > 0) {
      // back after a drop-out: the app shows the level so far, not a fresh green
      this.phoneSend(call, {type: 'risk', call_id: call.callId, risk: toUi(call.tracker.state()), ts});
    }
    this.emit(call, {type: 'analyser', analyser: 'phone', reason: 'phone app connected'});
    if (call.unprotected) {
      call.unprotected = false;
      this.emitStatus(call, 'protected', 'phone app reconnected');
    }
  }

  /** No app is analysing this call: /ui must say so instead of showing the last (green) level. */
  private markUnprotected(call: Call, detail: string) {
    call.unprotected = true;
    this.emit(call, {type: 'analyser', analyser: 'phone', reason: detail});
    this.emitStatus(call, 'unprotected', detail);
  }

  // ---- sockets --------------------------------------------------------------------------------

  private audioSocket(url: URL): Response {
    const call = this.calls.get(url.searchParams.get('call') ?? '');
    const tok = url.searchParams.get('token') ?? '';
    if (!call || call.ended || !safeEqual(tok, call.audioToken)) {
      return json({error: 'unauthorized'}, 403);
    }
    const pair = new WebSocketPair();
    const [client, server] = [pair[0], pair[1]];
    server.accept();
    arrayBuffers(server);
    call.audio = server;
    call.wsRequested = true; // audio has arrived (sim calls have no Vonage leg)
    this.emitStatus(call, 'listening');
    this.startAnalysis(call);
    server.addEventListener('message', ev => {
      // Binary frames are the caller's PCM, as Vonage sends it: straight to the phone. (Text frames
      // are Vonage's websocket:connected event and DTMF.) No instanceof: the runtime's ArrayBuffer
      // can come from another realm.
      const pcm = asBinary(ev.data);
      if (pcm && !call.ended) {
        this.phoneSend(call, pcm);
      }
    });
    const closed = () => {
      if (call.audio === server) {
        call.audio = null;
      }
      if (call.sim && !call.ended) {
        setTimeout(() => this.endCall(call, 'sim audio finished'), SIM_PHONE_GRACE_MS);
      }
    };
    server.addEventListener('close', closed);
    server.addEventListener('error', closed);
    return new Response(null, {status: 101, webSocket: client});
  }

  private phoneSocket(request: Request, url: URL): Response {
    if (url.searchParams.has('token')) {
      return json({error: 'send the token as Authorization: Bearer or an auth message'}, 400);
    }
    const expected = this.env.PHONE_TOKEN ?? '';
    if (!expected) {
      return json({error: 'PHONE_TOKEN is not set on the server'}, 503);
    }
    const header = (request.headers.get('Authorization') ?? '').replace(/^Bearer\s+/i, '').trim();
    if (header && !safeEqual(header, expected)) {
      return json({error: 'unauthorized'}, 403);
    }
    const pair = new WebSocketPair();
    const [client, server] = [pair[0], pair[1]];
    server.accept();
    let authed = false;
    let lastSeen = Date.now();
    const accept = () => {
      authed = true;
      const old = this.phone;
      this.phone = server;
      if (old && old !== server) {
        try {
          old.close(4000, 'replaced by a new phone app connection');
        } catch {
          // already closed
        }
      }
      console.log('phone app connected');
      server.send(JSON.stringify({
        type: 'hello',
        analysis_mode: 'phone',
        sample_rate: SAMPLE_RATE,
        calls: [...this.calls.values()].filter(c => !c.ended).map(c => ({call_id: c.callId, sim: c.sim})),
      }));
      for (const call of this.calls.values()) {
        if (!call.ended) {
          call.phoneStarted = false;
          this.startAnalysis(call);
        }
      }
      this.broadcast({type: 'phone', connected: true, ts: Date.now() / 1000});
    };
    if (header) {
      accept();
    }
    const authTimer = setTimeout(() => {
      if (!authed) {
        try {
          server.send(JSON.stringify({type: 'error', detail: 'auth failed'}));
          server.close(1008, 'auth');
        } catch {
          // gone
        }
      }
    }, AUTH_TIMEOUT_MS);
    server.addEventListener('message', ev => {
      lastSeen = Date.now();
      if (typeof ev.data !== 'string') {
        return; // the app sends JSON only
      }
      let msg: Record<string, unknown>;
      try {
        msg = JSON.parse(ev.data);
      } catch {
        server.send(JSON.stringify({type: 'error', detail: 'not JSON'}));
        return;
      }
      if (!authed) {
        if (msg.type === 'auth' && typeof msg.token === 'string' && safeEqual(msg.token, expected)) {
          clearTimeout(authTimer);
          accept();
        } else {
          server.send(JSON.stringify({type: 'error', detail: 'auth failed'}));
          server.close(1008, 'auth');
        }
        return;
      }
      if (server !== this.phone) {
        return;
      }
      this.state.waitUntil(this.phoneMessage(server, msg).catch(e => {
        console.error('phone message failed', (e as Error).name);
        server.send(JSON.stringify({type: 'error', detail: 'server error'}));
      }));
    });
    const gone = () => {
      clearTimeout(authTimer);
      clearInterval(watchdog);
      if (this.phone === server) {
        this.phone = null;
        console.log('phone app disconnected');
        for (const call of this.calls.values()) {
          call.phoneStarted = false;
          if (!call.ended) {
            this.markUnprotected(call, PHONE_LOST);
          }
        }
        this.broadcast({type: 'phone', connected: false, ts: Date.now() / 1000});
      }
    };
    // A phone that loses its network without closing the socket: no ping for 30 s means gone.
    const watchdog = setInterval(() => {
      if (Date.now() - lastSeen > PHONE_SILENCE_MS) {
        try {
          server.close(4001, 'no ping');
        } catch {
          // already closed
        }
        gone();
      }
    }, 5000);
    server.addEventListener('close', gone);
    server.addEventListener('error', gone);
    return new Response(null, {status: 101, webSocket: client});
  }

  private uiSocket(): Response {
    const pair = new WebSocketPair();
    const [client, server] = [pair[0], pair[1]];
    server.accept();
    const timer = setTimeout(() => server.close(1008, 'auth'), AUTH_TIMEOUT_MS);
    server.addEventListener('message', ev => {
      if (this.uis.has(server) || typeof ev.data !== 'string') {
        return;
      }
      try {
        const msg = JSON.parse(ev.data);
        const expected = this.env.UI_TOKEN ?? '';
        if (msg.type === 'auth' && expected && safeEqual(String(msg.token ?? ''), expected)) {
          clearTimeout(timer);
          this.uis.add(server);
          server.send(JSON.stringify({type: 'hello', phone_connected: this.phone !== null}));
          return;
        }
      } catch {
        // fall through
      }
      server.close(1008, 'auth');
    });
    const gone = () => this.uis.delete(server);
    server.addEventListener('close', gone);
    server.addEventListener('error', gone);
    return new Response(null, {status: 101, webSocket: client});
  }

  // ---- the phone app's messages ---------------------------------------------------------------

  private async phoneMessage(link: WebSocket, msg: Record<string, unknown>) {
    const kind = msg.type;
    if (kind === 'ping') {
      link.send(JSON.stringify({type: 'pong', ts: Date.now() / 1000}));
      return;
    }
    if (kind !== 'turn' && kind !== 'skip' && kind !== 'hang_up') {
      link.send(JSON.stringify({type: 'error', detail: `unknown message type ${JSON.stringify(kind)}`}));
      return;
    }
    const callId = typeof msg.call_id === 'string' ? msg.call_id : '';
    const call = this.calls.get(callId);
    if (!call || call.ended) {
      link.send(JSON.stringify({type: 'error', call_id: callId, detail: 'no such call'}));
      return;
    }
    if (kind === 'hang_up') {
      console.log('hang-up from the phone app', call.callId);
      await this.hangup(call);
      return;
    }
    if (kind === 'skip') {
      return;
    }
    const scores = msg.scores;
    if (!scores || typeof scores !== 'object' || Array.isArray(scores)) {
      link.send(JSON.stringify({type: 'error', call_id: call.callId, detail: 'scores must be an object of tactic -> probability'}));
      return;
    }
    const text = typeof msg.text === 'string' ? msg.text.slice(0, MAX_TEXT).trim() : '';
    if (!text) {
      return; // no words: same as a skip
    }
    const ms = (v: unknown) => (typeof v === 'number' && Number.isFinite(v) && v >= 0 ? v : 0);
    await this.processTurn(call, text, scores as Record<string, unknown>, ms(msg.stt_ms), ms(msg.tagger_ms));
  }

  // ---- the turn pipeline (server/calls.py process_turn, phone branch) -------------------------

  private async processTurn(call: Call, rawText: string, rawScores: Record<string, unknown>, sttMs: number, taggerMs: number) {
    const text = normalizeStt(rawText);
    call.turnIdx += 1;
    for (const w of wordsOf(text)) {
      call.words.add(w);
    }
    const scores = asScores(rawScores);
    // Reading out our own OTP code is not a credential request.
    const readout = call.otp !== null && call.otp.candidate(text) !== null;
    if (readout) {
      scores.credential_request = 0;
    }
    const state = call.tracker.update(scores);
    this.trackMax(call, state);
    const tags = TACTICS.filter(t => scores[t] >= 0.5);
    const ts = Date.now() / 1000;
    this.broadcast({
      type: 'turn',
      call_id: call.callId,
      speaker: 'caller',
      turn: call.turnIdx,
      text,
      tags: tags.length ? tags : ['none'],
      scores: Object.fromEntries(TACTICS.map(t => [t, Math.round(scores[t] * 1000) / 1000])),
      risk: toUi(state),
      latency_ms: Math.round(taggerMs * 10) / 10,
      tagger: 'phone',
      analysed_on: 'phone',
      stt_ms: Math.round(sttMs * 10) / 10,
      ts,
    });
    this.phoneSend(call, {type: 'risk', call_id: call.callId, turn: call.turnIdx, risk: toUi(state), ts});
    console.log('turn', call.callId, call.turnIdx, tags.join(',') || 'none', state.level, state.score.toFixed(2));

    if (readout && call.otp?.status === 'pending') {
      this.checkOtp(call, text);
    }
    if (!call.otpStarted && scores.claims_relative >= CLAIMS_RELATIVE_MIN_P) {
      call.otpStarted = true;
      await this.startOtp(call);
    }
    this.maybeWarn(call, call.tracker.state());
  }

  // ---- warnings -------------------------------------------------------------------------------

  private relativeName(call: Call): string | null {
    return call.otp ? call.otp.relative : findRelativeInWords(call.words, this.relatives);
  }

  private maybeWarn(call: Call, state: RiskState) {
    if ((state.level !== 'orange' && state.level !== 'red') || !call.ledger.shouldPlay(state.level)) {
      return;
    }
    call.ledger.mark(state.level);
    const text = warningText(state.claim, state.level, this.relativeName(call));
    this.state.waitUntil(this.playWarning(call, state.level, state.claim, text, state.reason));
  }

  /** Speak `text` into Oma's leg only (no local TTS here: the UI and the app show it). */
  private async playWarning(call: Call, level: string, claim: string, text: string, reason = '') {
    let via = 'ui_only';
    if (!call.sim && call.omaUuid && this.vonage.configured) {
      try {
        await this.vonage.talk(call.omaUuid, text);
        via = 'vonage_talk';
      } catch (e) {
        console.warn('talk into Oma\'s leg failed', (e as Error).message);
      }
    }
    this.emitAction(call, 'warning_played', text, {via, level, claim, reason});
    console.log('warning', call.callId, level, claim, via);
  }

  // ---- OTP ------------------------------------------------------------------------------------

  private async startOtp(call: Call) {
    const relatives = this.relatives;
    if (!Object.keys(relatives).length) {
      this.emitAction(call, 'otp_unavailable', 'no saved relatives (RELATIVES)', {ok: false});
      return;
    }
    const name = findRelativeInWords(call.words, relatives);
    const targets = name ? {[name]: relatives[name]} : {...relatives};
    const session = new OtpSession(name, Object.values(targets), newCode());
    let via = 'sim';
    let sent = 0;
    if (call.sim || !this.vonage.configured) {
      sent = Object.keys(targets).length; // never send real SMS for simulated calls
      if (!call.sim) {
        via = 'not_sent';
      }
    } else {
      via = 'sms';
      const sms = smsText(session.code, name);
      for (const number of Object.values(targets)) {
        try {
          await this.vonage.sendSms(number, sms);
          sent += 1;
        } catch (e) {
          console.error('OTP SMS failed', (e as Error).message);
        }
      }
    }
    if (sent === 0 || via === 'not_sent') {
      this.emitAction(call, 'otp_unavailable', `could not send the code to ${session.label}`, {via, ok: false});
      return;
    }
    session.startedAt = Date.now();
    call.otp = session;
    this.emitAction(call, 'otp_sent', `code sent to ${session.label}`, {
      via,
      relative: session.label,
      recipients: sent,
      timeout_s: OTP_TIMEOUT_MS / 1000,
      ...(call.sim ? {code: session.code} : {}), // sim only: lets the test client read the code out
    });
    call.otpTimer = setTimeout(() => {
      if (call.otp === session && session.status === 'pending' && !call.ended) {
        this.otpFailed(call, `no code within ${OTP_TIMEOUT_MS / 1000} s`);
      }
    }, OTP_TIMEOUT_MS);
    if (call.ledger.shouldPlay('orange')) {
      call.ledger.mark('orange');
      await this.playWarning(call, 'orange', 'relative', warningText('relative', 'orange', name), 'code check started');
    }
  }

  private checkOtp(call: Call, text: string) {
    const session = call.otp;
    if (!session || session.status !== 'pending') {
      return;
    }
    const candidate = session.candidate(text);
    if (candidate === null) {
      return;
    }
    const status = session.checkLocal(candidate);
    if (status === 'verified') {
      const state = call.tracker.markVerified(true);
      this.emitAction(call, 'otp_verified', `${session.label} confirmed by code`);
      this.emitRisk(call, state);
    } else if (status === 'failed') {
      this.otpFailed(call, 'wrong code twice');
    } else {
      this.emitAction(call, 'otp_wrong', `wrong code, ${session.attemptsLeft} attempt left`, {ok: false});
    }
  }

  private otpFailed(call: Call, why: string) {
    if (call.otp) {
      call.otp.status = 'failed';
    }
    const state = call.tracker.markVerified(false);
    this.emitAction(call, 'otp_failed', why, {ok: false});
    this.emitRisk(call, state);
    this.maybeWarn(call, state);
  }

  // ---- sim (ENABLE_SIM=1, UI_TOKEN): a test client plays Vonage ---------------------------------

  private async sim(request: Request, url: URL): Promise<Response> {
    if (url.pathname === '/sim/call' && request.method === 'POST') {
      const call = this.newCall(`sim-${token(4)}`, {sim: true, from: 'sim'});
      this.emitStatus(call, 'connected');
      setTimeout(() => {
        if (!call.ended && !call.wsRequested) {
          this.endCall(call, 'sim call got no audio');
        }
      }, 30_000);
      const audioUrl = `${this.base.replace(/^https:/, 'wss:')}/audio?call=${encodeURIComponent(call.callId)}&token=${call.audioToken}`;
      return json({call_id: call.callId, audio_url: audioUrl, phone_connected: this.phone !== null});
    }
    if (url.pathname === '/sim/end' && request.method === 'POST') {
      const body = (await request.json().catch(() => ({}))) as {call_id?: string};
      const call = this.calls.get(String(body.call_id ?? ''));
      if (call) {
        this.endCall(call, 'sim ended');
      }
      return json({ok: Boolean(call)});
    }
    return json({error: 'not found'}, 404);
  }
}

export {VonageError};
