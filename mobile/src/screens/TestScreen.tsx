// Developer screen: runs a bundled synthetic call through the same on-device pipeline the relay
// uses (600 ms endpointing -> whisper -> tagger) and shows transcript, tags and per-turn latency.
// Fixtures are synthetic benchmark scripts (never real calls); nothing is written to disk.

import React, {useEffect, useRef, useState} from 'react';
import {Pressable, ScrollView, StyleSheet, Text, View} from 'react-native';
import DeviceInfo from 'react-native-device-info';
import * as FS from '@dr.pogodin/react-native-fs';
import {SHORT_LABEL, TACTICS, TAGGERS, Tactic, TaggerSlot, WHISPERS, WhisperSlot} from '../config';
import {engine, TurnResult} from '../engine';
import {Endpointer} from '../pipeline/endpointer';
import {FIXTURES} from '../generated/fixtures';
import {MODEL_INFO} from '../generated/modelInfo';
import {SYSTEM_PROMPT_SHA1} from '../generated/systemPrompt';
import {useStore} from '../useStore';
import type {Fixture} from '../fixtureTypes';

type RunRecord = {
  fixture: string;
  pass: number;
  tagger: TaggerSlot;
  whisper: WhisperSlot;
  summary: Record<string, number>;
  turns: Array<Record<string, unknown>>;
};

// Timings, tags, probabilities and memory only: never audio or transcript text (CONTRACT: never on disk).
async function saveResults(data: {runs: RunRecord[]; parity: unknown[]; loads?: unknown[]}): Promise<string> {
  const dir = `${FS.DocumentDirectoryPath}/bench`;
  const name = `run-${new Date().toISOString().replace(/[:.]/g, '-')}.json`;
  const doc = {
    created: new Date().toISOString(),
    device: {
      model: DeviceInfo.getModel(),
      deviceId: DeviceInfo.getDeviceId(),
      system: `${DeviceInfo.getSystemName()} ${DeviceInfo.getSystemVersion()}`,
      emulator: await DeviceInfo.isEmulator(),
      totalMemoryMb: (await DeviceInfo.getTotalMemory()) / 1048576,
    },
    models: MODEL_INFO,
    tagger: {slot: engine.taggerSlot, label: TAGGERS[engine.taggerSlot].label, info: engine.tagger.info},
    whisper: {slot: engine.whisperSlot, label: WHISPERS[engine.whisperSlot].label, info: engine.stt.info},
    promptSha1: SYSTEM_PROMPT_SHA1,
    engine: engine.state,
    ...data,
  };
  try {
    await FS.mkdir(dir);
    await FS.writeFile(`${dir}/${name}`, JSON.stringify(doc, null, 1), 'utf8');
    return `Documents/bench/${name}`;
  } catch (e) {
    return `not saved: ${(e as Error).message}`;
  }
}

function decodePcm(b64: string): Int16Array {
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) {
    bytes[i] = bin.charCodeAt(i);
  }
  return new Int16Array(bytes.buffer, 0, bytes.length >> 1);
}

function pct(xs: number[], q: number): number {
  if (xs.length === 0) {
    return 0;
  }
  const s = [...xs].sort((a, b) => a - b);
  const pos = (q / 100) * (s.length - 1);
  const lo = Math.floor(pos);
  const hi = Math.ceil(pos);
  return s[lo] + (s[hi] - s[lo]) * (pos - lo);
}

const mb = (b: number) => `${Math.round(b / 1048576)} MB`;

export type AutoRun = {kind: 'all' | 'one'; nonce: number};

export function TestScreen({auto}: {auto?: AutoRun | null}) {
  const e = useStore(engine);
  const [fixture, setFixture] = useState(FIXTURES[0]?.id ?? '');
  const [turns, setTurns] = useState<TurnResult[]>([]);
  const [running, setRunning] = useState(false);
  const [mem, setMem] = useState('');
  const [saved, setSaved] = useState('');
  const fx = FIXTURES.find(f => f.id === fixture);

  // One pass of a fixture through the pipeline. Returns timings, tags and memory (no text).
  async function runFixture(f: Fixture, pass: number, show: boolean): Promise<RunRecord> {
    if (show) {
      setTurns([]);
    }
    const before = await DeviceInfo.getUsedMemory();
    let peak = before;
    const pcm = decodePcm(f.pcmBase64);
    const ep = new Endpointer();
    const segs = [];
    for (let off = 0; off < pcm.length; off += 320) {
      segs.push(...ep.feed(pcm.subarray(off, off + 320)));
    }
    const last = ep.flush();
    if (last) {
      segs.push(last);
    }
    const out: TurnResult[] = [];
    for (let i = 0; i < segs.length; i++) {
      // Each segment as if it had just ended: latency is measured from here, like on a live call.
      const seg = {...segs[i], endedAt: performance.now()};
      const r = await engine.analyse(seg, i);
      out.push(r);
      if (show) {
        setTurns([...out]);
      }
      peak = Math.max(peak, await DeviceInfo.getUsedMemory());
      console.log(
        `[snitch-test] ${f.id} pass=${pass} turn=${i} audio_s=${r.audioS.toFixed(2)} stt_ms=${Math.round(r.sttMs)} ` +
          `tagger_ms=${Math.round(r.taggerMs)} total_ms=${Math.round(r.doneAt - r.endedAt)} parse=${r.parseOk} ` +
          `tags=${r.scores ? TACTICS.filter(t => r.scores![t] >= 0.5).join(',') || 'none' : '-'}` +
          (r.error ? ` error=${r.error}` : ''),
      );
    }
    const after = await DeviceInfo.getUsedMemory();
    const stt = out.map(t => t.sttMs);
    const tag = out.filter(t => t.scores).map(t => t.taggerMs);
    const tot = out.map(t => t.doneAt - t.endedAt);
    const summary = {
      turns: out.length,
      stt_p50: pct(stt, 50),
      stt_p95: pct(stt, 95),
      tagger_p50: pct(tag, 50),
      tagger_p95: pct(tag, 95),
      total_p50: pct(tot, 50),
      total_p95: pct(tot, 95),
      total_max: Math.max(...tot),
      mem_before_mb: before / 1048576,
      mem_peak_mb: peak / 1048576,
      mem_after_mb: after / 1048576,
    };
    console.log(`[snitch-summary] ${f.id} pass=${pass} ${JSON.stringify(summary)}`);
    if (show) {
      setMem(`memory ${mb(before)} -> peak ${mb(peak)}`);
    }
    return {
      fixture: f.id,
      pass,
      tagger: engine.taggerSlot,
      whisper: engine.whisperSlot,
      summary,
      turns: out.map(t => ({
        index: t.index,
        audio_s: t.audioS,
        stt_ms: t.sttMs,
        tagger_ms: t.taggerMs,
        total_ms: t.doneAt - t.endedAt,
        parse_ok: t.parseOk,
        tag_mode: t.tagMode ?? null,
        scores: t.scores,
        expected: f.expected[t.index]?.labels ?? null,
        error: t.error ?? null,
      })),
    };
  }

  // Default scoring (skeleton) and full generation on the script's clean text: p per tactic for
  // the llama-server comparison, and the largest gap between the two modes on the phone.
  async function parityFixture(f: Fixture) {
    const rows = [];
    for (let i = 0; i < f.expected.length; i++) {
      const r = await engine.tagger.scores(f.expected[i].text);
      const full = await engine.tagger.scoresFull(f.expected[i].text);
      const p = TACTICS.map(t => r.scores[t]);
      const pFull = TACTICS.map(t => full.scores[t]);
      const gap = Math.max(...p.map((v, k) => Math.abs(v - pFull[k])));
      rows.push({fixture: f.id, tagger: engine.taggerSlot, turn: i, mode: r.mode, ms: r.ms, ms_full: full.ms,
        parse_ok: r.parseOk, p, p_full: pFull, max_gap_vs_full: gap});
      console.log(`[snitch-parity] ${f.id} turn=${i} mode=${r.mode} ms=${Math.round(r.ms)} full_ms=${Math.round(full.ms)} ` +
        `gap=${gap.toFixed(4)} p=${p.map(v => v.toFixed(4)).join(',')}`);
    }
    return rows;
  }

  async function run() {
    if (!fx || running) {
      return;
    }
    setRunning(true);
    try {
      const rec = await runFixture(fx, 1, true);
      setSaved(await saveResults({runs: [rec], parity: []}));
    } finally {
      setRunning(false);
    }
  }

  // Parity check against llama-server: tag the script's clean caller text (no STT) and log the
  // 10 probabilities. scripts/parity_check.py sends the same texts to the laptop's llama-server.
  async function parity() {
    if (!fx || running) {
      return;
    }
    setRunning(true);
    try {
      setSaved(await saveResults({runs: [], parity: await parityFixture(fx)}));
    } finally {
      setRunning(false);
    }
  }

  // Everything RESULTS.md needs: each fixture twice (cold, warm) plus the parity check.
  async function bench() {
    if (running) {
      return;
    }
    setRunning(true);
    try {
      const runs: RunRecord[] = [];
      for (const pass of [1, 2]) {
        for (const f of FIXTURES) {
          runs.push(await runFixture(f, pass, f.id === fixture));
        }
      }
      const par = [];
      for (const f of FIXTURES) {
        par.push(...(await parityFixture(f)));
      }
      setSaved(await saveResults({runs, parity: par}));
    } finally {
      setRunning(false);
    }
  }

  // Side by side on the device: every whisper x tagger pair, both calls cold and warm, plus the
  // parity check per tagger. One results file. Restores the models that were selected.
  async function benchAll() {
    if (running) {
      return;
    }
    setRunning(true);
    const keep = {t: engine.taggerSlot, w: engine.whisperSlot};
    try {
      const runs: RunRecord[] = [];
      const par = [];
      const loads = [];
      for (const w of Object.keys(WHISPERS) as WhisperSlot[]) {
        if (engine.whisperSlot !== w || !engine.stt.ready) {
          await engine.switchWhisper(w);
        }
        for (const t of Object.keys(TAGGERS) as TaggerSlot[]) {
          if (engine.taggerSlot !== t || !engine.tagger.ready) {
            await engine.switchTagger(t);
          }
          loads.push({whisper: w, tagger: t, stt: engine.stt.info, taggerInfo: engine.tagger.info,
            memMb: (await DeviceInfo.getUsedMemory()) / 1048576});
          for (const pass of [1, 2]) {
            for (const f of FIXTURES) {
              runs.push(await runFixture(f, pass, f.id === fixture));
            }
          }
          if (w === 'ft') {
            for (const f of FIXTURES) {
              par.push(...(await parityFixture(f)));
            }
          }
        }
      }
      setSaved(await saveResults({runs, parity: par, loads}));
    } finally {
      if (engine.whisperSlot !== keep.w) {
        await engine.switchWhisper(keep.w);
      }
      if (engine.taggerSlot !== keep.t) {
        await engine.switchTagger(keep.t);
      }
      setRunning(false);
    }
  }

  // A benchmark requested by URL starts once, as soon as both models are ready.
  const autoDone = useRef<number | null>(null);
  const modelsReady = e.stt.state === 'ready' && e.tagger.state === 'ready';
  useEffect(() => {
    if (auto && modelsReady && !running && autoDone.current !== auto.nonce) {
      autoDone.current = auto.nonce;
      if (auto.kind === 'all') {
        benchAll();
      } else {
        bench();
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [auto, modelsReady, running]);

  const stt = turns.map(t => t.sttMs);
  const tag = turns.filter(t => t.scores).map(t => t.taggerMs);
  const tot = turns.map(t => t.doneAt - t.endedAt);

  return (
    <ScrollView style={styles.root} contentContainerStyle={styles.content}>
      <Text style={styles.h}>On-device pipeline</Text>
      <Text style={styles.meta}>whisper: {e.stt.state} {e.stt.detail}</Text>
      <Text style={styles.meta}>tagger: {e.tagger.state} {e.tagger.detail}</Text>
      <Text style={styles.meta}>
        qwen {MODEL_INFO.qwen} · lfm {MODEL_INFO.lfm} · ft {MODEL_INFO.whisperFt} · stock {MODEL_INFO.whisperStock} · prompt
        sha1 {SYSTEM_PROMPT_SHA1.slice(0, 12)}
      </Text>
      <View style={styles.row}>
        {(Object.keys(TAGGERS) as TaggerSlot[]).map(k => (
          <Pressable
            key={k}
            disabled={running}
            onPress={() => engine.switchTagger(k)}
            style={[styles.pick, engine.taggerSlot === k && styles.pickOn]}>
            <Text style={styles.pickText}>tagger: {TAGGERS[k].label}</Text>
          </Pressable>
        ))}
        {(Object.keys(WHISPERS) as WhisperSlot[]).map(k => (
          <Pressable
            key={k}
            disabled={running}
            onPress={() => engine.switchWhisper(k)}
            style={[styles.pick, engine.whisperSlot === k && styles.pickOn]}>
            <Text style={styles.pickText}>whisper: {WHISPERS[k].label}</Text>
          </Pressable>
        ))}
      </View>

      <View style={styles.row}>
        {FIXTURES.map(f => (
          <Pressable key={f.id} onPress={() => setFixture(f.id)} style={[styles.pick, f.id === fixture && styles.pickOn]}>
            <Text style={styles.pickText}>{f.isScam ? 'scam' : 'real'}: {f.title}</Text>
          </Pressable>
        ))}
      </View>
      <Pressable
        onPress={run}
        disabled={running || !engine.ready}
        style={[styles.run, (running || !engine.ready) && styles.runOff]}>
        <Text style={styles.runText}>{running ? 'Running...' : engine.ready ? `Run ${fx?.id ?? ''}` : 'Models loading...'}</Text>
      </Pressable>

      <Pressable onPress={parity} disabled={running || !engine.ready} style={[styles.par, (running || !engine.ready) && styles.runOff]}>
        <Text style={styles.parText}>Parity check: tag the script text</Text>
      </Pressable>
      <Pressable onPress={bench} disabled={running || !engine.ready} style={[styles.par, (running || !engine.ready) && styles.runOff]}>
        <Text style={styles.parText}>Benchmark: both calls twice + parity</Text>
      </Pressable>
      <Pressable onPress={benchAll} disabled={running || !engine.ready} style={[styles.par, (running || !engine.ready) && styles.runOff]}>
        <Text style={styles.parText}>Benchmark all models (whisper x tagger)</Text>
      </Pressable>
      {saved ? <Text style={styles.meta}>results: {saved}</Text> : null}

      {turns.length > 0 && (
        <Text style={styles.sum}>
          {turns.length} turns · STT p50 {Math.round(pct(stt, 50))} ms · tagger p50 {Math.round(pct(tag, 50))} ms · turn
          end to scores p50 {Math.round(pct(tot, 50))} ms, max {Math.round(Math.max(...tot))} ms {mem ? `· ${mem}` : ''}
        </Text>
      )}

      {turns.map(t => {
        const exp = fx?.expected[t.index];
        return (
          <View key={t.index} style={styles.turn}>
            <Text style={styles.turnHead}>
              turn {t.index + 1} · {t.audioS.toFixed(1)} s audio · STT {Math.round(t.sttMs)} ms · tagger {Math.round(t.taggerMs)} ms
              {t.parseOk || !t.scores ? '' : ' · unparseable'}
            </Text>
            <Text style={styles.text}>{t.text || '(no words)'}</Text>
            {t.error ? <Text style={styles.err}>{t.error}</Text> : null}
            {t.scores && (
              <View style={styles.chips}>
                {TACTICS.filter(k => t.scores![k] >= 0.05).map(k => (
                  <View key={k} style={[styles.chip, t.scores![k] >= 0.5 ? styles.chipOn : styles.chipWeak]}>
                    <Text style={styles.chipText}>
                      {SHORT_LABEL[k]} {t.scores![k].toFixed(2)}
                    </Text>
                  </View>
                ))}
                {TACTICS.every(k => t.scores![k] < 0.05) && <Text style={styles.none}>no tactic</Text>}
              </View>
            )}
            {exp && (
              <Text style={styles.exp}>
                script: {exp.labels.length ? exp.labels.map(l => SHORT_LABEL[l as Tactic] ?? l).join(', ') : 'no tactic'}
              </Text>
            )}
          </View>
        );
      })}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  root: {flex: 1, backgroundColor: '#0f141a'},
  content: {padding: 16, paddingBottom: 40},
  h: {color: '#fff', fontSize: 22, fontWeight: '700', marginBottom: 6},
  meta: {color: '#9fb0c0', fontSize: 12, marginBottom: 2},
  row: {flexDirection: 'row', flexWrap: 'wrap', marginTop: 12},
  pick: {borderColor: '#3a4756', borderWidth: 1, borderRadius: 8, paddingVertical: 8, paddingHorizontal: 10, marginRight: 8, marginBottom: 8},
  pickOn: {backgroundColor: '#25415e', borderColor: '#4f8fd6'},
  pickText: {color: '#fff', fontSize: 13},
  run: {backgroundColor: '#2f7de1', borderRadius: 10, paddingVertical: 12, alignItems: 'center', marginTop: 4},
  runOff: {opacity: 0.5},
  runText: {color: '#fff', fontSize: 16, fontWeight: '700'},
  par: {borderColor: '#3a4756', borderWidth: 1, borderRadius: 10, paddingVertical: 8, alignItems: 'center', marginTop: 8},
  parText: {color: '#9fb0c0', fontSize: 13},
  sum: {color: '#ffd166', fontSize: 13, marginTop: 12},
  turn: {backgroundColor: '#18212b', borderRadius: 10, padding: 12, marginTop: 10},
  turnHead: {color: '#9fb0c0', fontSize: 12},
  text: {color: '#fff', fontSize: 15, marginTop: 6},
  err: {color: '#ff6b6b', fontSize: 13, marginTop: 4},
  chips: {flexDirection: 'row', flexWrap: 'wrap', marginTop: 8},
  chip: {borderRadius: 12, paddingVertical: 3, paddingHorizontal: 8, marginRight: 6, marginBottom: 6},
  chipOn: {backgroundColor: '#c0262d'},
  chipWeak: {backgroundColor: '#3a4756'},
  chipText: {color: '#fff', fontSize: 12, fontWeight: '600'},
  none: {color: '#7CFC9A', fontSize: 12},
  exp: {color: '#7f8fa0', fontSize: 12, marginTop: 2},
});
