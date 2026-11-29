/**
 * Snitch phone app: on-device speech-to-text and scam-tactic tagger for Oma's phone.
 * docs/CONTRACT.md "Phone app".
 */

import React, {useEffect, useState} from 'react';
import {Alert, Linking, Pressable, StatusBar, StyleSheet, Text, View} from 'react-native';
import {SafeAreaProvider, SafeAreaView} from 'react-native-safe-area-context';
import {engine} from './src/engine';
import {relay} from './src/relay/RelayClient';
import {OmaScreen} from './src/screens/OmaScreen';
import {SettingsScreen} from './src/screens/SettingsScreen';
import {AutoRun, TestScreen} from './src/screens/TestScreen';
import {loadSettings, parseConnectLink, phoneUrl, saveSettings} from './src/settings';

type Tab = 'oma' | 'test' | 'settings';
const TABS: Array<[Tab, string]> = [
  ['oma', 'Oma'],
  ['test', 'Test'],
  ['settings', 'Settings'],
];

export default function App() {
  const [tab, setTab] = useState<Tab>('oma');
  const [auto, setAuto] = useState<AutoRun | null>(null);

  // snitchphone://bench-all or snitchphone://bench start a benchmark on the Test screen, so a run
  // on the iPhone can be started from the Mac: xcrun devicectl device process launch --payload-url
  // snitchphone://connect?url=...&token=... pairs the app with a server (QR code from
  // scripts/pair_qr.py, scanned with the iPhone camera): it asks before saving, so a random web page
  // can't point Oma's app at another server.
  useEffect(() => {
    const handle = (url: string | null | undefined) => {
      const pair = url ? parseConnectLink(url) : null;
      if (pair) {
        Alert.alert('Connect Snitch?', `Use the Snitch server at\n${phoneUrl(pair.url)}`, [
          {text: 'Cancel', style: 'cancel'},
          {
            text: 'Connect',
            onPress: async () => {
              await saveSettings(pair);
              relay.start(phoneUrl(pair.url), pair.token);
              setTab('oma');
            },
          },
        ]);
        return;
      }
      const m = url?.match(/^snitchphone:\/\/(bench-all|bench)\b/);
      if (m) {
        setTab('test');
        setAuto({kind: m[1] === 'bench-all' ? 'all' : 'one', nonce: Date.now()});
      }
    };
    Linking.getInitialURL().then(handle);
    const sub = Linking.addEventListener('url', e => handle(e.url));
    return () => sub.remove();
  }, []);

  useEffect(() => {
    engine.load();
    loadSettings().then(s => {
      if (s.url) {
        relay.start(phoneUrl(s.url), s.token);
      }
    });
  }, []);

  return (
    <SafeAreaProvider>
      <StatusBar barStyle="light-content" />
      <SafeAreaView style={styles.root} edges={['top']}>
        <View style={styles.tabs}>
          {TABS.map(([k, label]) => (
            <Pressable key={k} onPress={() => setTab(k)} style={[styles.tab, tab === k && styles.tabOn]}>
              <Text style={[styles.tabText, tab === k && styles.tabTextOn]}>{label}</Text>
            </Pressable>
          ))}
        </View>
        <View style={styles.body}>
          {tab === 'oma' && <OmaScreen />}
          {tab === 'test' && <TestScreen auto={auto} />}
          {tab === 'settings' && <SettingsScreen />}
        </View>
      </SafeAreaView>
    </SafeAreaProvider>
  );
}

const styles = StyleSheet.create({
  root: {flex: 1, backgroundColor: '#0f141a'},
  tabs: {flexDirection: 'row', paddingHorizontal: 12, paddingVertical: 8},
  tab: {flex: 1, paddingVertical: 8, borderRadius: 8, alignItems: 'center'},
  tabOn: {backgroundColor: '#25415e'},
  tabText: {color: '#9fb0c0', fontSize: 15, fontWeight: '600'},
  tabTextOn: {color: '#fff'},
  body: {flex: 1},
});
