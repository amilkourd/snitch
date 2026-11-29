// What Oma sees: one big colour, a short reason, one big Hang up button.

import React from 'react';
import {Pressable, StyleSheet, Text, View} from 'react-native';
import {useSafeAreaInsets} from 'react-native-safe-area-context';
import {engine, EngineStatus} from '../engine';
import {relay} from '../relay/RelayClient';
import {useStore} from '../useStore';

const LOOK = {
  unprotected: {bg: '#4a4f57', title: 'Not protected', sub: ''},
  idle: {bg: '#2b3440', title: 'No call', sub: 'Snitch is listening for calls'},
  green: {bg: '#1f8a4c', title: 'All good', sub: 'Nothing suspicious so far'},
  orange: {bg: '#d9822b', title: 'Be careful', sub: ''},
  red: {bg: '#c0262d', title: 'Scam warning', sub: ''},
} as const;

const modelFailed = (s: EngineStatus) => s.stt.state === 'error' || s.tagger.state === 'error';

function modelLine(s: EngineStatus, mode: string): string {
  if (modelFailed(s)) {
    const why = s.stt.state === 'error' ? s.stt.detail : s.tagger.detail;
    return `On-phone analysis is off (${why}). ${mode === 'auto' ? 'The laptop checks the call instead.' : 'Calls are not checked.'}`;
  }
  if (s.stt.state !== 'ready' || s.tagger.state !== 'ready') {
    return 'Loading the on-phone models...';
  }
  return 'On-phone analysis ready';
}

export function OmaScreen() {
  const r = useStore(relay);
  const e = useStore(engine);
  const insets = useSafeAreaInsets();
  const connected = r.conn === 'connected';
  // Never a stale green: without a live link to Snitch (or with the models down and no laptop to
  // fall back on) Oma is told she is not protected.
  const unprotected = !connected || (modelFailed(e) && r.mode !== 'auto');
  const key = unprotected ? 'unprotected' : r.callActive ? r.risk?.level ?? 'green' : r.risk && r.callId ? r.risk.level : 'idle';
  const look = LOOK[key];
  const lastWarning = r.risk && (r.risk.level === 'orange' || r.risk.level === 'red') ? `Last warning: ${r.risk.reason}` : '';
  const reason = unprotected
    ? r.dropped
      ? `Phone disconnected during the call. ${lastWarning || 'Reconnecting...'}`
      : r.conn === 'off' || r.conn === 'error'
        ? 'Snitch is not connected (see Settings)'
        : r.conn === 'auth_failed'
          ? 'Wrong token (see Settings)'
          : connected
            ? 'The on-phone models are not working'
            : 'Phone disconnected from Snitch. Reconnecting...'
    : r.risk?.reason && key !== 'idle' && key !== 'green'
      ? r.risk.reason
      : look.sub;

  return (
    <View style={[styles.root, {backgroundColor: look.bg, paddingBottom: insets.bottom + 16}]}>
      <View style={styles.top}>
        <View style={[styles.dot, {backgroundColor: connected ? '#7CFC9A' : '#ffd166'}]} />
        <Text style={styles.small}>
          {connected ? (r.callActive ? (r.sim ? 'Test call in progress' : 'Call in progress') : 'Connected') :
            r.conn === 'off' ? 'Not connected (see Settings)' : r.conn === 'auth_failed' ? 'Wrong token (see Settings)' : 'Connecting...'}
        </Text>
      </View>

      <View style={styles.center}>
        <Text style={styles.title} accessibilityRole="header">{look.title}</Text>
        {reason ? <Text style={styles.reason}>{reason}</Text> : null}
        {r.actions.length > 0 && key !== 'idle' && key !== 'unprotected' ? <Text style={styles.action}>{r.actions[r.actions.length - 1]}</Text> : null}
      </View>

      <Pressable
        accessibilityRole="button"
        accessibilityLabel="Hang up"
        disabled={!r.callActive || !connected}
        onPress={() => relay.hangUp()}
        style={({pressed}) => [styles.hang, (!r.callActive || !connected) && styles.hangOff, pressed && styles.hangPressed]}>
        <Text style={styles.hangText}>Hang up</Text>
      </Pressable>

      <Text style={styles.foot}>
        {modelLine(e, r.mode)}
        {r.lastE2eMs !== null ? `  ·  last turn ${(r.lastE2eMs / 1000).toFixed(2)} s` : ''}
        {r.analyser === 'server' && r.callActive ? '  ·  laptop is analysing' : ''}
      </Text>
    </View>
  );
}

const styles = StyleSheet.create({
  root: {flex: 1, paddingHorizontal: 20},
  top: {flexDirection: 'row', alignItems: 'center', paddingTop: 12},
  dot: {width: 10, height: 10, borderRadius: 5, marginRight: 8},
  small: {color: '#fff', fontSize: 16, opacity: 0.9},
  center: {flex: 1, justifyContent: 'center', alignItems: 'center'},
  title: {color: '#fff', fontSize: 52, fontWeight: '800', textAlign: 'center'},
  reason: {color: '#fff', fontSize: 26, marginTop: 18, textAlign: 'center', fontWeight: '600'},
  action: {color: '#fff', fontSize: 18, marginTop: 14, opacity: 0.9, textAlign: 'center'},
  hang: {backgroundColor: '#111', borderRadius: 28, paddingVertical: 30, alignItems: 'center', marginBottom: 14},
  hangOff: {opacity: 0.35},
  hangPressed: {opacity: 0.7},
  hangText: {color: '#fff', fontSize: 34, fontWeight: '800'},
  foot: {color: '#fff', fontSize: 13, opacity: 0.85, textAlign: 'center'},
});
