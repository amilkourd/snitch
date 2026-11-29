// Vonage REST client for Workers: RS256 application JWT signed with WebCrypto, plain fetch, a
// timeout on every call (port of server/vonage_client.py). Errors throw VonageError; callers show
// them and keep the call alive.

export class VonageError extends Error {}

const TIMEOUT_MS = 5000;
const JWT_TTL_S = 900;
export const AUDIO_CONTENT_TYPE = 'audio/l16;rate=16000';

export type VonageConfig = {
  applicationId: string;
  privateKeyPem: string;
  number: string; // VONAGE_NUMBER
  apiBase: string;
  smsFrom: string;
  warningLanguage: string;
  warningStyle: number;
};

export const conversationName = (callerUuid: string) => `snitch-${callerUuid}`;
export const callerNcco = (name: string) => [{action: 'conversation', name, startOnEnter: true, endOnExit: true}];
export const omaNcco = (name: string) => [{action: 'conversation', name, startOnEnter: true, endOnExit: true}];
/** The audio socket hears only the caller and can speak only to Oma. */
export const websocketNcco = (name: string, callerUuid: string, omaUuid: string) => [
  {action: 'conversation', name, canHear: [callerUuid], canSpeak: [omaUuid]},
];

export function e164Digits(n: string): string {
  const d = n.replace(/\D/g, '');
  return d.startsWith('00') ? d.slice(2) : d;
}

function b64url(data: ArrayBuffer | Uint8Array | string): string {
  const bytes = typeof data === 'string' ? new TextEncoder().encode(data) : new Uint8Array(data);
  let s = '';
  for (const b of bytes) {
    s += String.fromCharCode(b);
  }
  return btoa(s).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

function pemBody(pem: string): Uint8Array {
  const b64 = pem.replace(/-----[^-]+-----/g, '').replace(/\s+/g, '');
  const bin = atob(b64);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) {
    out[i] = bin.charCodeAt(i);
  }
  return out;
}

/** Wraps a PKCS#1 RSA key ("BEGIN RSA PRIVATE KEY") into PKCS#8 for WebCrypto. */
function pkcs1ToPkcs8(pkcs1: Uint8Array): Uint8Array {
  const derLen = (n: number) => (n < 0x80 ? [n] : n < 0x100 ? [0x81, n] : [0x82, n >> 8, n & 0xff]);
  const algo = [0x30, 0x0d, 0x06, 0x09, 0x2a, 0x86, 0x48, 0x86, 0xf7, 0x0d, 0x01, 0x01, 0x01, 0x05, 0x00];
  const octet = [0x04, ...derLen(pkcs1.length)];
  const inner = [0x02, 0x01, 0x00, ...algo, ...octet];
  const total = inner.length + pkcs1.length;
  const out = new Uint8Array([0x30, ...derLen(total), ...inner, ...pkcs1]);
  return out;
}

export class Vonage {
  private key: CryptoKey | null = null;
  private jwt = '';
  private jwtExp = 0;

  constructor(private cfg: VonageConfig) {}

  get configured(): boolean {
    return Boolean(this.cfg.applicationId && this.cfg.privateKeyPem && this.cfg.number);
  }

  private async token(): Promise<string> {
    const now = Math.floor(Date.now() / 1000);
    if (this.jwt && now < this.jwtExp - 60) {
      return this.jwt;
    }
    if (!this.key) {
      const pem = this.cfg.privateKeyPem;
      let der = pemBody(pem);
      if (pem.includes('BEGIN RSA PRIVATE KEY')) {
        der = pkcs1ToPkcs8(der);
      }
      try {
        this.key = await crypto.subtle.importKey('pkcs8', der, {name: 'RSASSA-PKCS1-v1_5', hash: 'SHA-256'}, false, ['sign']);
      } catch {
        throw new VonageError('private key not usable');
      }
    }
    const header = b64url(JSON.stringify({alg: 'RS256', typ: 'JWT'}));
    const claims = b64url(
      JSON.stringify({application_id: this.cfg.applicationId, iat: now, exp: now + JWT_TTL_S, jti: crypto.randomUUID()}),
    );
    const sig = await crypto.subtle.sign('RSASSA-PKCS1-v1_5', this.key, new TextEncoder().encode(`${header}.${claims}`));
    this.jwt = `${header}.${claims}.${b64url(sig)}`;
    this.jwtExp = now + JWT_TTL_S;
    return this.jwt;
  }

  private async request(method: string, path: string, body?: unknown): Promise<Response> {
    if (!this.configured) {
      throw new VonageError('Vonage is not configured');
    }
    try {
      return await fetch(this.cfg.apiBase + path, {
        method,
        headers: {Authorization: `Bearer ${await this.token()}`, 'Content-Type': 'application/json'},
        body: body === undefined ? undefined : JSON.stringify(body),
        signal: AbortSignal.timeout(TIMEOUT_MS),
      });
    } catch (e) {
      if (e instanceof VonageError) {
        throw e;
      }
      throw new VonageError(`${method} ${path}: ${(e as Error).name}`);
    }
  }

  private static async check(resp: Response, what: string) {
    if (resp.status >= 400) {
      let detail = '';
      try {
        const info = (await resp.json()) as {title?: string; detail?: string};
        detail = info.title || info.detail || '';
      } catch {
        // no JSON body
      }
      throw new VonageError(`${what}: HTTP ${resp.status} ${detail}`.trim());
    }
  }

  async createPhoneLeg(to: string, ncco: unknown, eventUrl: string): Promise<string> {
    const resp = await this.request('POST', '/v1/calls', {
      to: [{type: 'phone', number: e164Digits(to)}],
      from: {type: 'phone', number: e164Digits(this.cfg.number)},
      ncco,
      event_url: [eventUrl],
    });
    await Vonage.check(resp, 'create call');
    return String(((await resp.json()) as {uuid: string}).uuid);
  }

  async createWebsocketLeg(uri: string, callId: string, ncco: unknown, eventUrl: string): Promise<string> {
    const resp = await this.request('POST', '/v1/calls', {
      to: [{type: 'websocket', uri, 'content-type': AUDIO_CONTENT_TYPE, headers: {call_id: callId}}],
      from: {type: 'phone', number: e164Digits(this.cfg.number)},
      ncco,
      event_url: [eventUrl],
    });
    await Vonage.check(resp, 'create websocket leg');
    return String(((await resp.json()) as {uuid: string}).uuid);
  }

  async talk(legUuid: string, text: string): Promise<void> {
    const resp = await this.request('PUT', `/v1/calls/${legUuid}/talk`, {
      text,
      language: this.cfg.warningLanguage,
      style: this.cfg.warningStyle,
      loop: 1,
      level: '1',
    });
    await Vonage.check(resp, 'talk');
  }

  async hangup(legUuid: string): Promise<void> {
    const resp = await this.request('PUT', `/v1/calls/${legUuid}`, {action: 'hangup'});
    if (resp.status === 400 || resp.status === 404) {
      return; // already gone
    }
    await Vonage.check(resp, 'hangup');
  }

  async sendSms(to: string, text: string): Promise<void> {
    const resp = await this.request('POST', '/v1/messages', {
      message_type: 'text',
      channel: 'sms',
      to: e164Digits(to),
      from: this.cfg.smsFrom || e164Digits(this.cfg.number),
      text,
    });
    await Vonage.check(resp, 'send sms');
  }
}

/** Vonage signed webhooks: HS256 JWT in `Authorization: Bearer ...` (only when a secret is set). */
export async function verifySignedWebhook(auth: string | null, secret: string): Promise<boolean> {
  if (!auth || !auth.toLowerCase().startsWith('bearer ')) {
    return false;
  }
  const parts = auth.slice(7).trim().split('.');
  if (parts.length !== 3) {
    return false;
  }
  const key = await crypto.subtle.importKey('raw', new TextEncoder().encode(secret), {name: 'HMAC', hash: 'SHA-256'}, false, ['sign']);
  const sig = await crypto.subtle.sign('HMAC', key, new TextEncoder().encode(`${parts[0]}.${parts[1]}`));
  if (b64url(sig) !== parts[2]) {
    return false;
  }
  try {
    const payload = JSON.parse(atob(parts[1].replace(/-/g, '+').replace(/_/g, '/'))) as {iat?: number};
    return typeof payload.iat === 'number' && Math.abs(Date.now() / 1000 - payload.iat) < 3600;
  } catch {
    return false;
  }
}
