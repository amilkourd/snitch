// Vonage signed webhooks: only a JWT signed with our signature secret, from Vonage, recent, and
// for our application and account gets through.
import {expect, it} from 'vitest';
import {verifySignedWebhook} from '../src/vonage';

const SECRET = 'test-signature-secret';
const NOW = 1_800_000_000;

const b64url = (data: ArrayBuffer | string) => {
  const bytes = typeof data === 'string' ? new TextEncoder().encode(data) : new Uint8Array(data);
  return btoa(String.fromCharCode(...bytes)).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
};

async function jwt(claims: Record<string, unknown>, secret = SECRET, alg = 'HS256'): Promise<string> {
  const head = `${b64url(JSON.stringify({alg, typ: 'JWT'}))}.${b64url(JSON.stringify(claims))}`;
  const key = await crypto.subtle.importKey('raw', new TextEncoder().encode(secret), {name: 'HMAC', hash: 'SHA-256'}, false, ['sign']);
  return `Bearer ${head}.${b64url(await crypto.subtle.sign('HMAC', key, new TextEncoder().encode(head)))}`;
}

const good = {iss: 'Vonage', iat: NOW - 5, jti: 'x', api_key: 'abc123', application_id: 'app-1'};
const check = {secret: SECRET, applicationId: 'app-1', apiKey: 'abc123', nowS: NOW};

it('accepts a genuine Vonage webhook', async () => {
  expect(await verifySignedWebhook(await jwt(good), check)).toBeNull();
  expect(await verifySignedWebhook(await jwt({...good, application_id: undefined}), check)).toBeNull();
});

it('refuses everything else', async () => {
  const cases: [string | null, string][] = [
    [null, 'no bearer token'],
    ['Bearer not.a', 'not a JWT'],
    [await jwt(good, 'other-secret'), 'bad signature'],
    [await jwt(good, SECRET, 'none'), 'wrong algorithm'],
    [await jwt({...good, iss: 'Someone'}), 'wrong issuer'],
    [await jwt({...good, iat: NOW - 3600}), 'expired or missing iat'],
    [await jwt({...good, iat: undefined}), 'expired or missing iat'],
    [await jwt({...good, application_id: 'app-2'}), 'other application'],
    [await jwt({...good, api_key: 'zzz'}), 'other account'],
  ];
  for (const [auth, why] of cases) {
    expect(await verifySignedWebhook(auth, check)).toBe(why);
  }
  expect(await verifySignedWebhook(await jwt(good), {...check, secret: ''})).toBe('no signature secret');
});

it('reports a body that does not match payload_hash without refusing it', async () => {
  const body = '{"uuid":"u1","status":"answered"}';
  const d = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(body));
  const hash = [...new Uint8Array(d)].map(b => b.toString(16).padStart(2, '0')).join('');
  const seen: string[] = [];
  expect(await verifySignedWebhook(await jwt({...good, payload_hash: hash}), check, body, m => seen.push(m))).toBeNull();
  expect(seen).toEqual([]);
  expect(await verifySignedWebhook(await jwt({...good, payload_hash: hash}), check, body + ' ', m => seen.push(m))).toBeNull();
  expect(seen).toHaveLength(1);
});
