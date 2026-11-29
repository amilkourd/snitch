/**
 * Snitch phone app: on-device speech-to-text and scam-tactic tagger for Oma's phone.
 * docs/CONTRACT.md "Phone app".
 */

import React, {useEffect, useState} from 'react';
import {Pressable, StatusBar, StyleSheet, Text, View} from 'react-native';
import {SafeAreaProvider, SafeAreaView} from 'react-native-safe-area-context';
import {engine} from './src/engine';
import {relay} from './src/relay/RelayClient';
import {OmaScreen} from './src/screens/OmaScreen';
import {SettingsScreen} from './src/screens/SettingsScreen';
import {TestScreen} from './src/screens/TestScreen';
import {loadSettings, phoneUrl} from './src/settings';

type Tab = 'oma' | 'test' | 'settings';
const TABS: Array<[Tab, string]> = [
  ['oma', 'Oma'],
  ['test', 'Test'],
  ['settings', 'Settings'],
];

export default function App() {
  const [tab, setTab] = useState<Tab>('oma');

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
          {tab === 'test' && <TestScreen />}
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
