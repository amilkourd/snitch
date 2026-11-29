// Relay settings (server URL + PHONE_TOKEN) live in the device keychain / keystore, never in
// git, never in plain storage.

import * as Keychain from 'react-native-keychain';

export type RelaySettings = {url: string; token: string};

const SERVICE = 'snitch.relay';

export async function loadSettings(): Promise<RelaySettings> {
  try {
    const creds = await Keychain.getGenericPassword({service: SERVICE});
    if (creds) {
      const parsed = JSON.parse(creds.password);
      return {url: String(parsed.url ?? ''), token: String(parsed.token ?? '')};
    }
  } catch {
    // no settings yet, or the keychain is unavailable
  }
  return {url: '', token: ''};
}

export async function saveSettings(s: RelaySettings): Promise<void> {
  await Keychain.setGenericPassword('relay', JSON.stringify(s), {
    service: SERVICE,
    accessible: Keychain.ACCESSIBLE.AFTER_FIRST_UNLOCK_THIS_DEVICE_ONLY,
  });
}

/** Accepts "host:port", "http(s)://host" or a full ws(s) URL; returns the /phone websocket URL. */
export function phoneUrl(input: string): string {
  let u = input.trim();
  if (!u) {
    return '';
  }
  if (!/^[a-z]+:\/\//i.test(u)) {
    u = (/^(localhost|127\.|10\.|192\.168\.|172\.)/.test(u) ? 'ws://' : 'wss://') + u;
  }
  u = u.replace(/^http:/i, 'ws:').replace(/^https:/i, 'wss:');
  u = u.replace(/\/+$/, '');
  if (!/\/phone$/.test(u)) {
    u += '/phone';
  }
  return u;
}
