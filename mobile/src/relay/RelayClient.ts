// The /phone websocket client (docs/CONTRACT.md "Phone app", protocol in server/phone.py).
// server -> app: hello, call_start, binary caller PCM (16 kHz 16-bit LE mono), risk, action,
//                analyser, call_end, error, pong
// app -> server: auth (first message), turn {call_id,text,scores,stt_ms,tagger_ms}, skip, hang_up, ping
// Turn text is sent once and kept in memory only (the last few turns, for the screen).

import {Scores} from '../config';
import {engine, TurnResult} from '../engine';
import {Endpointer} from '../pipeline/endpointer';

export type Level = 'green' | 'orange' | 'red';
export type Risk = {level: Level; score: number; claim: string; reason: string};
export type ConnState = 'off' | 'connecting' | 'connected' | 'auth_failed' | 'error';

export type RelayState = {
  conn: ConnState;
  connDetail: string;
  callId: string | null;
  callActive: boolean;
  sim: boolean;
  analyser: string; // "phone" | "server" (auto mode can hand the call to the laptop)
  mode: string; // the server's analysis_mode: "phone" (cloud hub, no fallback) | "auto" | "server"
  dropped: boolean; // the link to the server broke during a call: that call is not protected
  risk: Risk | null;
  actions: string[];
  turns: TurnResult[]; // this call only, newest last, in memory
  lastE2eMs: number | null; // end of caller turn -> risk on screen
  error: string;
};

const INITIAL: RelayState = {
  conn: 'off',
  connDetail: '',
  callId: null,
  callActive: false,
  sim: false,
  analyser: '',
  mode: '',
  dropped: false,
  risk: null,
  actions: [],
  turns: [],
  lastE2eMs: null,
  error: '',
};

const PING_MS = 10000;
const SILENCE_MS = 25000; // no pong (or anything) for this long: the link is dead, reconnect
const MAX_TURNS_KEPT = 6;

type Listener = (s: RelayState) => void;

function actionText(ev: Record<string, unknown>): string {
  const a = String(ev.action ?? '');
  const detail = typeof ev.detail === 'string' ? ev.detail : '';
  const map: Record<string, string> = {
    warning_played: 'Warning played',
    otp_sent: 'Check code sent to the relative',
    otp_verified: 'Relative verified',
    otp_failed: 'Code check failed',
    otp_wrong: 'Wrong code',
    hung_up: 'Call ended',
  };
  return map[a] ? map[a] + (detail && a !== 'warning_played' ? `: ${detail}` : '') : a;
}

export class RelayClient {
  state: RelayState = INITIAL;
  private listeners = new Set<Listener>();
  private ws: WebSocket | null = null;
  private url = '';
  private token = '';
  private enabled = false;
  private retry = 0;
  private retryTimer: ReturnType<typeof setTimeout> | null = null;
  private pingTimer: ReturnType<typeof setInterval> | null = null;
  private endpointer: Endpointer | null = null;
  private turnIndex = 0;
  private pendingEnds: number[] = []; // endedAt of turns sent, waiting for their risk
  private leftover: Uint8Array | null = null;
  private lastSeen = 0;

  subscribe(fn: Listener): () => void {
    this.listeners.add(fn);
    fn(this.state);
    return () => this.listeners.delete(fn);
  }

  private patch(p: Partial<RelayState>) {
    this.state = {...this.state, ...p};
    this.listeners.forEach(fn => fn(this.state));
  }

  start(url: string, token: string) {
    this.stop();
    this.url = url.trim();
    this.token = token.trim();
    this.enabled = true;
    this.retry = 0;
    this.open();
  }

  stop() {
    this.enabled = false;
    if (this.retryTimer) {
      clearTimeout(this.retryTimer);
      this.retryTimer = null;
    }
    this.closeSocket();
    this.endCall();
    this.patch({conn: 'off', connDetail: ''});
  }

  hangUp() {
    if (this.state.callId) {
      this.send({type: 'hang_up', call_id: this.state.callId});
      this.patch({actions: [...this.state.actions, 'Hang-up requested']});
    }
  }

  private closeSocket() {
    if (this.pingTimer) {
      clearInterval(this.pingTimer);
      this.pingTimer = null;
    }
    const ws = this.ws;
    this.ws = null;
    if (ws) {
      ws.onopen = ws.onmessage = ws.onerror = ws.onclose = null;
      try {
        ws.close();
      } catch {
        // already closed
      }
    }
  }

  private open() {
    if (!this.url) {
      this.patch({conn: 'error', connDetail: 'no server URL in settings'});
      return;
    }
    this.patch({conn: 'connecting', connDetail: this.url});
    let ws: WebSocket;
    try {
      ws = new WebSocket(this.url);
    } catch (e) {
      this.patch({conn: 'error', connDetail: `bad URL: ${(e as Error).message}`});
      return;
    }
    (ws as unknown as {binaryType: string}).binaryType = 'arraybuffer';
    this.ws = ws;
    ws.onopen = () => {
      if (this.token) {
        ws.send(JSON.stringify({type: 'auth', token: this.token}));
      }
      this.lastSeen = Date.now();
      this.pingTimer = setInterval(() => {
        if (Date.now() - this.lastSeen > SILENCE_MS) {
          ws.onclose?.({code: 4001, reason: 'no answer from the server'} as WebSocketCloseEvent);
          return;
        }
        this.send({type: 'ping'});
      }, PING_MS);
    };
    ws.onmessage = ev => {
      this.lastSeen = Date.now();
      this.onMessage(ev.data);
    };
    ws.onerror = ev => {
      this.patch({connDetail: String((ev as unknown as {message?: string}).message ?? 'socket error')});
    };
    ws.onclose = ev => {
      this.closeSocket();
      if (this.state.callActive) {
        this.patch({dropped: true});
      }
      if (this.state.conn === 'auth_failed' || ev.code === 1008) {
        this.patch({conn: 'auth_failed', connDetail: 'the server refused the token'});
        this.endCall();
        return;
      }
      this.endCall();
      if (this.enabled) {
        const delay = Math.min(10000, 1000 * 2 ** this.retry++);
        this.patch({conn: 'connecting', connDetail: `reconnecting in ${Math.round(delay / 1000)} s`});
        this.retryTimer = setTimeout(() => this.open(), delay);
      }
    };
  }

  private send(msg: Record<string, unknown>) {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify(msg));
    }
  }

  private onMessage(data: unknown) {
    if (data instanceof ArrayBuffer) {
      this.onAudio(data);
      return;
    }
    let msg: Record<string, unknown>;
    try {
      msg = JSON.parse(String(data));
    } catch {
      return;
    }
    switch (msg.type) {
      case 'hello': {
        this.retry = 0;
        // Back online: a call still running is re-sent as call_start; otherwise it ended meanwhile.
        this.patch({conn: 'connected', connDetail: this.url, mode: String(msg.analysis_mode ?? ''), dropped: false});
        break;
      }
      case 'call_start':
        this.beginCall(String(msg.call_id), Boolean(msg.sim), String(msg.analyser ?? 'phone'));
        break;
      case 'call_end':
        if (msg.call_id === this.state.callId) {
          this.flushCall();
        }
        break;
      case 'risk': {
        const r = msg.risk as Risk | undefined;
        if (r && msg.call_id === this.state.callId) {
          // Only the answer to a turn carries "turn"; other risk events (after an OTP) don't time a turn.
          const ended = msg.turn !== undefined ? this.pendingEnds.shift() : undefined;
          this.patch({
            risk: {level: r.level, score: Number(r.score ?? 0), claim: String(r.claim ?? ''), reason: String(r.reason ?? '')},
            lastE2eMs: ended !== undefined ? performance.now() - ended : this.state.lastE2eMs,
          });
        }
        break;
      }
      case 'action':
        if (!msg.call_id || msg.call_id === this.state.callId) {
          this.patch({actions: [...this.state.actions, actionText(msg)].slice(-6)});
        }
        break;
      case 'analyser':
        if (msg.call_id === this.state.callId) {
          this.patch({analyser: String(msg.analyser ?? '')});
        }
        break;
      case 'error':
        if (msg.detail === 'auth failed') {
          this.patch({conn: 'auth_failed', connDetail: 'the server refused the token'});
        } else {
          this.patch({error: String(msg.detail ?? 'server error')});
        }
        break;
    }
  }

  private beginCall(callId: string, sim: boolean, analyser: string) {
    this.endpointer = new Endpointer();
    this.turnIndex = 0;
    this.pendingEnds = [];
    this.leftover = null;
    const same = callId === this.state.callId; // the same call again after a drop-out
    this.patch({
      callId,
      callActive: true,
      sim,
      analyser,
      dropped: false,
      risk: same ? this.state.risk : null,
      actions: same ? this.state.actions : [],
      turns: same ? this.state.turns : [],
      lastE2eMs: same ? this.state.lastE2eMs : null,
      error: '',
    });
  }

  private endCall() {
    this.endpointer = null;
    this.leftover = null;
    this.patch({callActive: false});
  }

  private flushCall() {
    const seg = this.endpointer?.flush();
    const callId = this.state.callId;
    if (seg && callId) {
      this.handleSegment(callId, seg);
    }
    this.endCall();
  }

  private onAudio(buf: ArrayBuffer) {
    if (!this.endpointer || !this.state.callId) {
      return;
    }
    let bytes = new Uint8Array(buf);
    if (this.leftover) {
      const merged = new Uint8Array(this.leftover.length + bytes.length);
      merged.set(this.leftover, 0);
      merged.set(bytes, this.leftover.length);
      bytes = merged;
      this.leftover = null;
    }
    const even = bytes.length - (bytes.length % 2);
    if (even < bytes.length) {
      this.leftover = bytes.slice(even);
    }
    const samples = new Int16Array(bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + even));
    const callId = this.state.callId;
    for (const seg of this.endpointer.feed(samples)) {
      this.handleSegment(callId, seg);
    }
  }

  private handleSegment(callId: string, seg: Parameters<typeof engine.analyse>[0]) {
    const index = this.turnIndex++;
    engine.analyse(seg, index).then(r => {
      if (callId !== this.state.callId) {
        return; // a turn from a call that already ended
      }
      if (r.scores) {
        this.send({
          type: 'turn',
          call_id: callId,
          text: r.text,
          scores: r.scores as Scores,
          stt_ms: Math.round(r.sttMs),
          tagger_ms: Math.round(r.taggerMs),
        });
        this.pendingEnds.push(r.endedAt);
      } else if (!r.error) {
        this.send({type: 'skip', call_id: callId}); // no words in this segment
      }
      // On a model error we send nothing: in auto mode the laptop takes over after 5 s.
      this.patch({
        turns: [...this.state.turns, r].slice(-MAX_TURNS_KEPT),
        error: r.error ?? this.state.error,
      });
    });
  }
}

export const relay = new RelayClient();
